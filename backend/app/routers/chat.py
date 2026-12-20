import os
import re
import time
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import desc, asc, func

from app.core.shopify_auth import ShopifySessionPrincipal, get_chat_principal
from app.database import get_db
from app.models.user import User
from app.models.product import Product
from app.models.invoice import Invoice
from app.models.supplier import Supplier

from app.services import ai_audit_service, gemini_service
from app.services.mcp_client import MCPClientWrapper

router = APIRouter(prefix="/api", tags=["Chat"])


# ======================================================================
# FORMAT PREFERENCE DETECTION
# ======================================================================

def detect_format_preference(query: str) -> str:
    """Detect whether user requested table, bullet points, numbered list, or descriptive format."""
    q = query.lower()
    if any(k in q for k in ["table", "tabular", "grid", "as a table", "in a table", "column"]):
        return "table"
    if any(k in q for k in ["bullet", "bullets", "bullet point", "bullet points", "bulleted", "in bullet"]):
        return "bullets"
    if any(k in q for k in ["number", "numbers", "numbered", "numbering", "ordered", "in number", "numbered list"]):
        return "numbered"
    if any(k in q for k in ["descriptive", "detailed", "detail", "explain", "paragraph", "description", "summary"]):
        return "descriptive"
    # Default to compact table for optimal horizontal scannability in compact modal windows
    return "table"


# ======================================================================
# COMPACT MODAL FORMATTERS
# ======================================================================

def format_products(products: list, format_style: str, title: str = None) -> str:
    """Format product lists into compact, horizontal/table markdown for modal display."""
    total = len(products)
    if total == 0:
        return "📦 **Inventory Status:** No products match the requested criteria.\n\n👉 [Browse All Inventory](/Inventory)"

    header = title or f"📦 **Products Found ({total})**"

    if format_style == "bullets":
        lines = [f"{header}\n"]
        for p in products:
            category = p.category or "General"
            sale_price = f"${float(p.sale_price):,.2f}"
            retail_price = f"${float(p.retail_price):,.2f}"
            stock_pill = f"🟢 {p.quantity} units" if p.quantity > 10 else f"⚠️ {p.quantity} units"
            lines.append(f"• **{p.name}** ({category}) — Stock: **{stock_pill}** | Sale: **{sale_price}** | Retail: {retail_price}")
        lines.append("\n👉 [View Inventory Table](/Inventory) | [New Invoice](/Invoices/Create)")
        return "\n".join(lines)

    elif format_style == "numbered":
        lines = [f"{header}\n"]
        for i, p in enumerate(products, 1):
            category = p.category or "General"
            sale_price = f"${float(p.sale_price):,.2f}"
            retail_price = f"${float(p.retail_price):,.2f}"
            lines.append(f"{i}. **{p.name}** | {category} | Stock: **{p.quantity}** | Sale: **{sale_price}** | Retail: {retail_price}")
        lines.append("\n👉 [View Inventory Table](/Inventory) | [New Invoice](/Invoices/Create)")
        return "\n".join(lines)

    elif format_style == "descriptive":
        lines = [f"{header}\n"]
        for i, p in enumerate(products, 1):
            category = p.category or "General"
            sale_price = f"${float(p.sale_price):,.2f}"
            retail_price = f"${float(p.retail_price):,.2f}"
            lines.append(f"{i}. **{p.name}** ({category}): **{p.quantity} units** in stock, selling at **{sale_price}** (Retail: {retail_price}).")
        lines.append("\n👉 [Manage Inventory](/Inventory)")
        return "\n".join(lines)

    else:
        # Default: clean, compact table
        lines = [
            f"{header}\n",
            "| # | Product Name | Category | Stock | Sale Price | Retail Price |",
            "|---|---|---|---|---|---|",
        ]
        for i, p in enumerate(products, 1):
            category = p.category or "General"
            sale_price = f"${float(p.sale_price):,.2f}"
            retail_price = f"${float(p.retail_price):,.2f}"
            stock_badge = f"{p.quantity} units" if p.quantity > 5 else f"⚠️ {p.quantity} units"
            lines.append(f"| {i} | **{p.name}** | {category} | {stock_badge} | **{sale_price}** | {retail_price} |")
        lines.append("\n👉 [Manage Inventory](/Inventory) | [Create Invoice](/Invoices/Create)")
        return "\n".join(lines)


def format_single_product(p: Product) -> str:
    """Compact horizontal product card with instant action links."""
    sale_price = f"${float(p.sale_price):,.2f}"
    retail_price = f"${float(p.retail_price):,.2f}"
    purchase_price = f"${float(p.purchase_price):,.2f}"
    status_pill = "🟢 In Stock" if p.quantity > 5 else ("⚠️ Low Stock" if p.quantity > 0 else "🔴 Out of Stock")

    return (
        f"📦 **{p.name}** | *{p.category or 'General'}*\n\n"
        f"| Field | Value |\n"
        f"|---|---|\n"
        f"| **Stock Available** | **{p.quantity} units** ({status_pill}) |\n"
        f"| **Sale Price** | **{sale_price}** |\n"
        f"| **Retail Price** | {retail_price} |\n"
        f"| **Purchase Cost** | {purchase_price} |\n"
        f"| **Product ID** | #{p.id} |\n\n"
        f"👉 [Edit Product](/Inventory/Edit/{p.id}) | [Inventory List](/Inventory) | [Bill Item](/Invoices/Create)"
    )


def format_invoices(invoices: list, format_style: str = "table", title: str = None) -> str:
    """Format invoices into a compact horizontal table with status badges."""
    total = len(invoices)
    if total == 0:
        return "🧾 **Invoices:** No invoices match the criteria.\n\n👉 [Create New Invoice](/Invoices/Create)"

    header = title or f"🧾 **Invoices ({total})**"

    lines = [
        f"{header}\n",
        "| Invoice # | Customer | Amount | Status | Date | Action |",
        "|---|---|---|---|---|---|",
    ]
    for inv in invoices:
        dt = inv.created_at.strftime("%b %d, %Y") if getattr(inv, "created_at", None) else "N/A"
        status_badge = "✅ Paid" if (inv.status or "").lower() == "paid" else f"⏳ {(inv.status or 'Unpaid').capitalize()}"
        amount_fmt = f"${float(inv.total_amount):,.2f}"
        lines.append(f"| #{inv.id} | **{inv.customer_name}** | **{amount_fmt}** | {status_badge} | {dt} | [View](/Invoices/View/{inv.id}) |")

    lines.append("\n👉 [View Invoices](/Invoices) | [Create Invoice](/Invoices/Create) | [Dashboard](/Home)")
    return "\n".join(lines)


def format_single_invoice(inv: Invoice) -> str:
    """Compact card for a specific invoice lookup."""
    dt = inv.created_at.strftime("%b %d, %Y %I:%M %p") if getattr(inv, "created_at", None) else "N/A"
    status_badge = "✅ Paid" if (inv.status or "").lower() == "paid" else f"⏳ {(inv.status or 'Unpaid').capitalize()}"
    amount_fmt = f"${float(inv.total_amount):,.2f}"

    return (
        f"🧾 **Invoice #{inv.id}** — **{inv.customer_name}**\n\n"
        f"| Details | Value |\n"
        f"|---|---|\n"
        f"| **Customer** | **{inv.customer_name}** ({inv.customer_email or 'No email'}) |\n"
        f"| **Total Amount** | **{amount_fmt}** |\n"
        f"| **Payment Status** | {status_badge} |\n"
        f"| **Date Created** | {dt} |\n\n"
        f"👉 [View Full Invoice](/Invoices/View/{inv.id}) | [Invoices List](/Invoices)"
    )


def format_customer_profile(customer_name: str, invoices: list) -> str:
    """Compact summary profile for a single customer."""
    total_orders = len(invoices)
    total_billed = sum(float(inv.total_amount) for inv in invoices)
    unpaid_balance = sum(float(inv.total_amount) for inv in invoices if (inv.status or "").lower() != "paid")
    customer_email = invoices[0].customer_email if invoices and invoices[0].customer_email else "Not provided"

    balance_pill = f"⏳ **${unpaid_balance:,.2f}** Unpaid" if unpaid_balance > 0 else "✅ **$0.00** (Fully Settled)"

    lines = [
        f"👤 **Customer Profile: {customer_name}**\n",
        f"| Metric | Details |",
        f"|---|---|",
        f"| **Email** | `{customer_email}` |",
        f"| **Total Orders** | **{total_orders} invoice(s)** |",
        f"| **Total Billed** | **${total_billed:,.2f}** |",
        f"| **Outstanding Balance** | {balance_pill} |",
        f"\n**Order History:**",
    ]

    for inv in invoices[:5]:
        dt = inv.created_at.strftime("%b %d, %Y") if getattr(inv, "created_at", None) else "N/A"
        badge = "✅ Paid" if (inv.status or "").lower() == "paid" else "⏳ Unpaid"
        lines.append(f"• Invoice **#{inv.id}** — ${float(inv.total_amount):,.2f} | {badge} | *{dt}*")

    lines.append(f"\n👉 [View Customer Invoices](/Invoices) | [Create Invoice for {customer_name}](/Invoices/Create)")
    return "\n".join(lines)


def format_customer_list(customers_map: dict) -> str:
    """Format customer intelligence table with balances."""
    if not customers_map:
        return "👥 **Customer Intelligence:** No customer records found.\n\n👉 [Create New Invoice](/Invoices/Create)"

    lines = [
        f"👥 **Customer Directory & Balances ({len(customers_map)})**\n",
        "| Customer Name | Orders | Total Billed | Balance Due | Status |",
        "|---|---|---|---|---|",
    ]

    for name, c in sorted(customers_map.items()):
        status_pill = f"⏳ Due (${c['unpaid']:,.2f})" if c['unpaid'] > 0 else "✅ Settled"
        lines.append(
            f"| **{name}** | {c['orders']} | ${c['total_spent']:,.2f} | **${c['unpaid']:,.2f}** | {status_pill} |"
        )

    lines.append("\n👉 [View Invoices](/Invoices) | [Dashboard](/Home)")
    return "\n".join(lines)


def format_sales_summary(invoices: list) -> str:
    """Format executive sales performance and revenue summary."""
    total_invoices = len(invoices)
    total_revenue = sum(float(inv.total_amount) for inv in invoices)
    paid_invoices = [inv for inv in invoices if (inv.status or "").lower() == "paid"]
    unpaid_invoices = [inv for inv in invoices if (inv.status or "").lower() != "paid"]

    paid_revenue = sum(float(inv.total_amount) for inv in paid_invoices)
    unpaid_revenue = sum(float(inv.total_amount) for inv in unpaid_invoices)
    avg_order = (total_revenue / total_invoices) if total_invoices > 0 else 0.0

    return (
        f"📊 **Executive Sales Performance Summary**\n\n"
        f"| Key Performance Indicator | Value |\n"
        f"|---|---|\n"
        f"| 💰 **Total Revenue Billed** | **${total_revenue:,.2f}** ({total_invoices} invoices) |\n"
        f"| ✅ **Cash Collected (Paid)** | **${paid_revenue:,.2f}** ({len(paid_invoices)} invoices) |\n"
        f"| ⏳ **Outstanding Receivables** | **${unpaid_revenue:,.2f}** ({len(unpaid_invoices)} invoices) |\n"
        f"| 📈 **Average Order Value** | **${avg_order:,.2f}** |\n\n"
        f"👉 [Manage Invoices](/Invoices) | [Create Invoice](/Invoices/Create) | [Home Dashboard](/Home)"
    )


# ======================================================================
# GEMINI GENERATIVE LLM INTEGRATION
# ======================================================================

def _active_products_query(db: Session):
    """Return a query for active (non-archived) ERP products."""
    return db.query(Product).filter(Product.is_archived.is_(False))


def _compute_data_version(db: Session) -> str:
    """Compute a lightweight live ERP state signature so cache auto-invalidates on DB changes."""
    p_stats = (
        db.query(
            func.count(Product.id),
            func.coalesce(func.sum(Product.quantity), 0),
            func.coalesce(func.sum(Product.sale_price), 0),
            func.coalesce(func.max(Product.id), 0),
        )
        .filter(Product.is_archived.is_(False))
        .one()
    )
    i_stats = db.query(
        func.count(Invoice.id),
        func.coalesce(func.sum(Invoice.total_amount), 0),
        func.coalesce(func.max(Invoice.id), 0),
    ).one()
    s_count = db.query(func.count(Supplier.id)).scalar() or 0
    return (
        f"p:{p_stats[0]}:{p_stats[1]}:{float(p_stats[2]):.2f}:{p_stats[3]}|"
        f"i:{i_stats[0]}:{float(i_stats[1]):.2f}:{i_stats[2]}|s:{s_count}"
    )


def call_gemini_llm(user_message: str, db: Session, api_key: str) -> str:
    """Call Google Gemini with live ERP database context and strict compact modal instructions."""
    try:
        from google import genai
    except ImportError as e:
        raise RuntimeError("Google GenAI package is not available. Falling back to local engine.") from e    

    # Gather live context from ERP database
    products = _active_products_query(db).all()
    invoices = db.query(Invoice).order_by(desc(Invoice.id)).all()
    suppliers = db.query(Supplier).all()

    p_summary = [
        f"- ID:{p.id} Name:{p.name} Category:{p.category or 'General'} Stock:{p.quantity} SalePrice:${float(p.sale_price):.2f} RetailPrice:${float(p.retail_price):.2f}"
        for p in products
    ]
    inv_summary = [
        f"- Inv#{inv.id} Customer:{inv.customer_name} Amount:${float(inv.total_amount):.2f} Status:{inv.status} Date:{inv.created_at.strftime('%Y-%m-%d') if inv.created_at else ''}"
        for inv in invoices
    ]
    sup_summary = [
        f"- ID:{s.id} Name:{s.name} Email:{s.email or ''} Phone:{s.phone or ''}"
        for s in suppliers
    ]

    system_context = (
        "You are an intelligent ERP AI Assistant embedded within an enterprise inventory and invoicing application.\n\n"
        "### CRITICAL QUERY UNDERSTANDING RULES (read carefully before responding):\n\n"
        "#### 1. STOCK vs PRICE — NEVER CONFUSE THESE TWO\n"
        "- **Stock / Quantity / Units / Inventory** = the physical count of items (integer, e.g. 100 units on shelf).\n"
        "  Keywords: stock, quantity, qty, units, items in stock, inventory count, available units.\n"
        "- **Price / Cost / Rate** = the monetary value of a product (decimal, prefixed with $ or currency).\n"
        "  Keywords: price, cost, rate, sale price, retail price, $.\n"
        "- If the user mentions 'stock' or 'quantity' and a bare number (without $ sign), treat the number as a **stock quantity**, NOT a price.\n"
        "- NEVER interpret a stock query as a price query. NEVER interpret a price query as a stock query.\n\n"
        "#### 2. EXACT INTENT EXTRACTION\n"
        "For every query, determine:\n"
        "  - Entity: products / invoices / customers / suppliers\n"
        "  - Field: stock quantity OR price OR invoice amount OR customer balance\n"
        "  - Operator: = (equal/exactly) | < (less than/under/below) | > (more than/above/over) | <= (at most) | >= (at least) | BETWEEN\n"
        "  - Value: the number the user specified\n\n"
        "#### 3. OPERATOR MAPPING (natural language → comparison)\n"
        "| User says | Means |\n"
        "|---|---|\n"
        "| equal to / exactly / is / = | == |\n"
        "| less than / under / below / fewer than / < | < |\n"
        "| greater than / more than / above / over / exceeds / > | > |\n"
        "| at least / minimum / >= | >= |\n"
        "| at most / maximum / <= | <= |\n"
        "| between X and Y | X <= value <= Y |\n\n"
        "#### 4. FILTER AND RESPOND WITH ACTUAL DATA\n"
        "- Look at the LIVE ERP data below and apply the exact filter the user asked for.\n"
        "- Return ONLY the rows that satisfy the condition. Do not return all products.\n"
        "- If no products match, say so explicitly.\n"
        "- Format results as a compact markdown table: columns = #, Product Name, Category, Stock (units), Sale Price.\n\n"
        "#### 5. RESPONSE FORMAT\n"
        "- Keep responses concise and scannable in a compact modal window.\n"
        "- Include navigation links at the end: [Inventory](/Inventory) | [Invoices](/Invoices) | [Dashboard](/Home).\n"
        "- Use status pills: ✅ Paid, ⏳ Unpaid, 🟢 In Stock (>10), ⚠️ Low Stock (≤10), 🔴 Out of Stock (0).\n\n"
        "### EXAMPLES:\n"
        "Query: 'products whose stock is less than 50'\n"
        "→ Filter: Product.quantity < 50 → Return matching products in a table.\n\n"
        "Query: 'products with price under $3000'\n"
        "→ Filter: Product.sale_price < 3000 → Return matching products in a table.\n\n"
        "Query: 'products whose stock is equal to 100'\n"
        "→ Filter: Product.quantity == 100 → Return ONLY products with exactly 100 units.\n\n"
        f"### LIVE ERP INVENTORY ({len(products)} products):\n" + ("\n".join(p_summary) if p_summary else "No products.") + "\n\n"
        f"### LIVE ERP INVOICES ({len(invoices)} invoices):\n" + ("\n".join(inv_summary) if inv_summary else "No invoices.") + "\n\n"
        f"### SUPPLIERS ({len(suppliers)} suppliers):\n" + ("\n".join(sup_summary) if sup_summary else "No suppliers.")
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=f"{system_context}\n\nUser Request: {user_message}",
    )

    # Extract usage metadata for audit logging
    usage = response.usage_metadata or {}
    input_tokens   = getattr(usage, "prompt_token_count",     0) or 0
    output_tokens  = getattr(usage, "candidates_token_count", 0) or 0
    cached_tokens  = getattr(usage, "cached_content_token_count", 0) or 0

    return response.text, {
        "input_tokens":  input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "cost_usd":      ai_audit_service.compute_cost(input_tokens, output_tokens, cached_tokens),
    }


# ======================================================================
# SMART LOCAL QUERY ENGINE (NLP & ENTITY RECOGNITION)
# ======================================================================

def smart_local_query_engine(user_msg: str, raw_msg: str, format_style: str, db: Session) -> str:
    """Robust local natural language query engine covering all 4 core pillars:
    1. Inventory & Stock (stock levels, low stock alerts, product details)
    2. Pricing & Catalog (price queries, extremes, categories, availability)
    3. Customer Data (customer lookup, order history, balances, contact info)
    4. Invoices & Sales (invoice status, revenue totals, recent transactions)
    """

    # Pre-fetch system entities for high-priority matching
    all_products = _active_products_query(db).all()
    all_invoices = db.query(Invoice).order_by(desc(Invoice.id)).all()
    all_suppliers = db.query(Supplier).all()

    # Aggregate customers
    customers_map: Dict[str, Dict[str, Any]] = {}
    for inv in all_invoices:
        c_name = (inv.customer_name or "").strip()
        if not c_name:
            continue
        amt = float(inv.total_amount)
        is_paid = (inv.status or "").lower() == "paid"
        if c_name not in customers_map:
            customers_map[c_name] = {
                "name": c_name,
                "email": inv.customer_email or "N/A",
                "orders": 0,
                "total_spent": 0.0,
                "unpaid": 0.0,
                "invoices": [],
            }
        customers_map[c_name]["orders"] += 1
        customers_map[c_name]["total_spent"] += amt
        if not is_paid:
            customers_map[c_name]["unpaid"] += amt
        customers_map[c_name]["invoices"].append(inv)

    # ------------------------------------------------------------------
    # INTENT INDICATOR DETECTION
    # ------------------------------------------------------------------
    is_stock_query = bool(re.search(
        r'\b(stock|quantity|qty|units?|items? in stock|available units?|inventory count|restock|in stock|out of stock|low stock)\b',
        user_msg,
    ))
    is_price_query = bool(re.search(
        r'\b(price|pricing|cost|costing|rate|rates|sale[ _]price|retail[ _]price|cheaper|cheap|cheapest|expensive|costliest|\$|dollars?)\b',
        user_msg,
    ))

    # Common generic words to exclude from entity name matching
    GENERIC_WORDS = {
        "product", "products", "item", "items", "stock", "invoice", "invoices",
        "price", "sale", "order", "cost", "all", "less", "more", "under", "over",
        "give", "show", "find", "list", "get", "whose", "with", "between",
    }

    # ------------------------------------------------------------------
    # PRIORITY 1: Specific Customer Entity Match (e.g. "Ahmad", "Ali", "who is Ahmad")
    # ------------------------------------------------------------------
    for c_name, c_data in customers_map.items():
        if c_name.lower() in GENERIC_WORDS:
            continue
        if re.search(r"\b" + re.escape(c_name.lower()) + r"\b", user_msg):
            return format_customer_profile(c_name, c_data["invoices"])

    # ------------------------------------------------------------------
    # PRIORITY 2: Specific Invoice Number Lookup (e.g. "invoice #25", "invoice 24")
    # ------------------------------------------------------------------
    m_inv_id = re.search(r'(?:invoice|inv)\s*(?:#|no\.?|num(?:ber)?)?\s*(\d+)', user_msg)
    if m_inv_id:
        target_id = int(m_inv_id.group(1))
        inv = db.query(Invoice).filter(Invoice.id == target_id).first()
        if inv:
            return format_single_invoice(inv)
        return f"🔍 **Invoice #{target_id} Not Found:** No invoice with ID #{target_id} exists.\n\n👉 [View All Invoices](/Invoices)"

    # ------------------------------------------------------------------
    # PRIORITY 3: Specific Product Entity Match (e.g. "PEL AC", "Clock", "CD 70")
    # ------------------------------------------------------------------
    # Only match specific product names when not performing a general numerical filter
    has_numerical_comparison = bool(re.search(
        r'(?:less than|<|under|below|smaller than|fewer than|<=|greater than|>|more than|above|over|exceeds?|>=|between|equal\s+to|exactly|is\s+exactly)\s*\$?\s*\d+',
        user_msg,
    ) or re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:equal\s+to|exactly|=|==)\s*\d+',
        user_msg,
    ))

    if not has_numerical_comparison:
        for p in all_products:
            p_name_lower = p.name.lower()
            if p_name_lower in GENERIC_WORDS:
                continue
            if len(p_name_lower) > 2 and re.search(r"\b" + re.escape(p_name_lower) + r"\b", user_msg):
                if any(w in user_msg for w in ["price", "cost", "how much", "rate"]):
                    return (
                        f"🏷️ **{p.name} Pricing:**\n\n"
                        f"• **Sale Price:** **${float(p.sale_price):,.2f}**\n"
                        f"• **Retail Price:** ${float(p.retail_price):,.2f}\n"
                        f"• **Current Stock:** {p.quantity} units ({'🟢 In Stock' if p.quantity > 5 else '⚠️ Low Stock'})\n\n"
                        f"👉 [Create Invoice with this item](/Invoices/Create) | [Edit Product](/Inventory/Edit/{p.id})"
                    )
                elif any(w in user_msg for w in ["stock", "quantity", "available", "units", "how many"]):
                    return (
                        f"📦 **{p.name} Stock Level:**\n\n"
                        f"• **Current Stock:** **{p.quantity} units** available\n"
                        f"• **Status:** {'🟢 Healthy Stock' if p.quantity > 10 else ('⚠️ Low Stock Alert' if p.quantity > 0 else '🔴 Out of Stock')}\n"
                        f"• **Category:** {p.category or 'General'}\n"
                        f"• **Sale Price:** ${float(p.sale_price):,.2f}\n\n"
                        f"👉 [Manage Inventory](/Inventory) | [Edit](/Inventory/Edit/{p.id})"
                    )
                return format_single_product(p)

    # ------------------------------------------------------------------
    # PILLAR 1: 📦 INVENTORY & STOCK FILTERS (Evaluated First for Stock Intents)
    # ------------------------------------------------------------------

    # 1-NEW. Exact Stock Equality: "stock equal to X", "stock is exactly X", "stock == X"
    m_stock_eq = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:equal\s*to|exactly|==|=)\s*(\d+)',
        user_msg,
    ) or re.search(
        r'(?:equal\s*to|exactly)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
        user_msg,
    )
    if not m_stock_eq and is_stock_query and not is_price_query:
        m_stock_eq = re.search(
            r'(?:whose\s+stock|stock\s+of|having\s+stock)\s+(?:is\s+)?(?:equal\s+to|exactly)?\s*(\d+)\b',
            user_msg,
        )

    if m_stock_eq:
        exact_val = int(m_stock_eq.group(1))
        matched = _active_products_query(db).filter(Product.quantity == exact_val).order_by(asc(Product.name)).all()
        if not matched:
            return (
                f"\U0001f50d **Stock Query (Quantity = {exact_val}):** No products currently have exactly **{exact_val} units** in stock.\n\n"
                f"\U0001f449 [Check Inventory](/Inventory)"
            )
        return format_products(matched, format_style, f"\U0001f4e6 **Products With Exactly {exact_val} Units in Stock ({len(matched)} matches):**")

        # 1A. Numerical Stock Filters: Less than / Under / Below / Fewer than
    m_stock_lt = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:less than|<|under|below|smaller than|fewer than|<=)\s*(\d+)',
        user_msg,
    ) or re.search(
        r'(?:less than|<|under|below|smaller than|fewer than|<=)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
        user_msg,
    )
    if not m_stock_lt and is_stock_query and not is_price_query:
        m_stock_lt = re.search(
            r'(?:less than|<|under|below|smaller than|fewer than|<=)\s*(\d+)',
            user_msg,
        )

    if m_stock_lt:
        threshold = int(m_stock_lt.group(1))
        matched = _active_products_query(db).filter(Product.quantity < threshold).order_by(asc(Product.quantity)).all()
        if not matched:
            min_prod = _active_products_query(db).order_by(asc(Product.quantity)).first()
            min_stock = min_prod.quantity if min_prod else 0
            return (
                f"🔍 **Stock Query (Quantity < {threshold}):** No products currently have stock less than {threshold} units.\n\n"
                f"Lowest stock on record is **{min_prod.name if min_prod else 'N/A'}** with **{min_stock} units**.\n\n"
                f"👉 [Check Inventory](/Inventory)"
            )
        return format_products(matched, format_style, f"⚠️ **Products With Stock Under {threshold} Units ({len(matched)} matches):**")

    # 1B. Numerical Stock Filters: Greater than / More than / Over / Above / Exceeds
    m_stock_gt = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:greater than|>|more than|above|over|exceeds?|>=)\s*(\d+)',
        user_msg,
    ) or re.search(
        r'(?:greater than|>|more than|above|over|exceeds?|>=)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
        user_msg,
    )
    if not m_stock_gt and is_stock_query and not is_price_query:
        m_stock_gt = re.search(
            r'(?:greater than|>|more than|above|over|exceeds?|>=)\s*(\d+)',
            user_msg,
        )

    if m_stock_gt:
        threshold = int(m_stock_gt.group(1))
        matched = _active_products_query(db).filter(Product.quantity > threshold).order_by(desc(Product.quantity)).all()
        if not matched:
            return f"🔍 **Stock Query (Quantity > {threshold}):** No products found with stock exceeding {threshold} units.\n\n👉 [Browse Inventory](/Inventory)"
        return format_products(matched, format_style, f"📦 **Products With Stock Over {threshold} Units ({len(matched)} matches):**")

    # 1B-EXT. Stock At Least (>=) / At Most (<=)
    m_stock_gte = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:at\s*least|minimum|>=|no\s+less\s+than)\s*(\d+)',
        user_msg,
    )
    if not m_stock_gte and is_stock_query and not is_price_query:
        m_stock_gte = re.search(
            r'(?:at\s*least|minimum)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
            user_msg,
        )
    if m_stock_gte:
        threshold = int(m_stock_gte.group(1))
        matched = _active_products_query(db).filter(Product.quantity >= threshold).order_by(desc(Product.quantity)).all()
        if not matched:
            return f"\U0001f50d **Stock Query (Quantity >= {threshold}):** No products found with at least {threshold} units.\n\n\U0001f449 [Browse Inventory](/Inventory)"
        return format_products(matched, format_style, f"\U0001f4e6 **Products With Stock \u2265 {threshold} Units ({len(matched)} matches):**")

    m_stock_lte = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:at\s*most|maximum|<=|no\s+more\s+than)\s*(\d+)',
        user_msg,
    )
    if not m_stock_lte and is_stock_query and not is_price_query:
        m_stock_lte = re.search(
            r'(?:at\s*most|maximum)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
            user_msg,
        )
    if m_stock_lte:
        threshold = int(m_stock_lte.group(1))
        matched = _active_products_query(db).filter(Product.quantity <= threshold).order_by(asc(Product.quantity)).all()
        if not matched:
            return f"\U0001f50d **Stock Query (Quantity <= {threshold}):** No products found with at most {threshold} units.\n\n\U0001f449 [Browse Inventory](/Inventory)"
        return format_products(matched, format_style, f"\U0001f4e6 **Products With Stock \u2264 {threshold} Units ({len(matched)} matches):**")

        # 1C. Stock Range: "stock between 10 and 50"
    m_stock_btw = re.search(
        r'(?:stock|quantity|qty|units?)\s*(?:is\s*)?(?:between)\s*(\d+)\s*(?:and|-)\s*(\d+)',
        user_msg,
    ) or re.search(
        r'(?:between)\s*(\d+)\s*(?:and|-)\s*(\d+)\s*(?:units?|items?|stock|quantity|qty)',
        user_msg,
    )
    if not m_stock_btw and is_stock_query and not is_price_query:
        m_stock_btw = re.search(
            r'(?:between)\s*(\d+)\s*(?:and|-)\s*(\d+)',
            user_msg,
        )

    if m_stock_btw:
        low = int(m_stock_btw.group(1))
        high = int(m_stock_btw.group(2))
        matched = _active_products_query(db).filter(Product.quantity >= low, Product.quantity <= high).order_by(asc(Product.quantity)).all()
        if not matched:
            return f"🔍 **Stock Query ({low} - {high} units):** No products found in this stock range.\n\n👉 [View Inventory](/Inventory)"
        return format_products(matched, format_style, f"📦 **Products With Stock Between {low} and {high} Units ({len(matched)} matches):**")

    # 1D. Stock Extremes: Lowest / Highest Stock
    if any(k in user_msg for k in ["lowest stock", "least stock", "minimum stock", "smallest stock"]):
        prod = _active_products_query(db).order_by(asc(Product.quantity)).first()
        if prod:
            return f"⚠️ **Lowest Stock Item:** **{prod.name}** has only **{prod.quantity} units** remaining (Category: *{prod.category or 'General'}*).\n\n👉 [Restock Item](/Inventory/Edit/{prod.id})"

    if any(k in user_msg for k in ["highest stock", "most stock", "maximum stock", "largest stock"]):
        prod = _active_products_query(db).order_by(desc(Product.quantity)).first()
        if prod:
            return f"📦 **Highest Stock Item:** **{prod.name}** has the largest inventory with **{prod.quantity} units** on hand.\n\n👉 [View Inventory](/Inventory)"

    # 1E. Low Stock / Out of Stock / Stock Alert
    if any(k in user_msg for k in ["out of stock", "zero stock", "no stock", "stock out"]):
        out_items = _active_products_query(db).filter(Product.quantity == 0).order_by(asc(Product.name)).all()
        if not out_items:
            return "✅ **No Out of Stock Items:** All products currently have inventory available.\n\n👉 [Inventory Dashboard](/Inventory)"
        return format_products(out_items, format_style, f"🔴 **Out of Stock Products ({len(out_items)} items):**")

    if any(k in user_msg for k in ["low stock", "stock alert", "reorder", "running low"]):
        threshold = 10
        low_items = _active_products_query(db).filter(Product.quantity <= threshold).order_by(asc(Product.quantity)).all()
        if not low_items:
            return "✅ **Stock Level Healthy:** All products currently have comfortable stock (> 10 units).\n\n👉 [Inventory Dashboard](/Inventory)"
        return format_products(low_items, format_style, f"⚠️ **Low Stock Alert (Stock ≤ {threshold} units):**")

    # 1F. Product Availability / In-Stock
    if any(k in user_msg for k in ["available products", "in stock", "availability", "available items"]):
        in_stock = _active_products_query(db).filter(Product.quantity > 0).all()
        return format_products(in_stock, format_style, f"📋 **Available Inventory ({len(in_stock)} In-Stock Items):**")

    # ------------------------------------------------------------------
    # PILLAR 2: 💰 PRICING & CATALOG FILTERS
    # ------------------------------------------------------------------
    # Only evaluate price filters if it's explicitly a price query OR not a stock query
    if is_price_query or (not is_stock_query and "$" in user_msg):
        # 2A. Price Range: "between $1000 and $5000" or "price between 100 and 500"
        m_price_btw = re.search(
            r'(?:price|cost|rate|sale[ _]price)\s*(?:between)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(?:and|-)\s*\$?\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        ) or re.search(
            r'(?:between)\s*\$\s*([\d,]+(?:\.\d+)?)\s*(?:and|-)\s*\$?\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        )
        if not m_price_btw and is_price_query:
            m_price_btw = re.search(
                r'(?:between)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(?:and|-)\s*\$?\s*([\d,]+(?:\.\d+)?)',
                user_msg,
            )

        if m_price_btw:
            low = float(m_price_btw.group(1).replace(",", ""))
            high = float(m_price_btw.group(2).replace(",", ""))
            matched = _active_products_query(db).filter(Product.sale_price >= low, Product.sale_price <= high).all()
            if not matched:
                return f"🔍 **Price Range (${low:,.2f} - ${high:,.2f}):** No products found in this price bracket.\n\n👉 [View Inventory](/Inventory)"
            return format_products(matched, format_style, f"🏷️ **Products Priced Between ${low:,.2f} and ${high:,.2f} ({len(matched)}):**")

        # 2B. Price Less Than / Under / Below / Cheaper
        m_price_lt = re.search(
            r'(?:price|cost|rate|sale[ _]price)\s*(?:is\s*)?(?:less than|under|below|cheaper than|smaller than|<=|<)\s*\$?\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        ) or re.search(
            r'(?:less than|<|under|below|cheaper than|smaller than|<=|<)\s*\$\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        )
        if not m_price_lt and is_price_query:
            m_price_lt = re.search(
                r'(?:less than|<|under|below|cheaper than|smaller than|<=|<)\s*\$?\s*([\d,]+(?:\.\d+)?)',
                user_msg,
            )

        if m_price_lt:
            target = float(m_price_lt.group(1).replace(",", ""))
            matched = _active_products_query(db).filter(Product.sale_price < target).order_by(asc(Product.sale_price)).all()
            if not matched:
                min_prod = _active_products_query(db).order_by(asc(Product.sale_price)).first()
                min_val = f"${float(min_prod.sale_price):,.2f}" if min_prod else "$0.00"
                return (
                    f"🔍 **Price Query (< ${target:,.2f}):** No products currently priced under **${target:,.2f}**.\n\n"
                    f"The lowest priced item is **{min_prod.name if min_prod else 'N/A'}** at **{min_val}**.\n\n"
                    f"👉 [Browse Inventory](/Inventory)"
                )
            return format_products(matched, format_style, f"🏷️ **Products Priced Under ${target:,.2f} ({len(matched)} items):**")

        # 2C. Price Greater Than / More Than / Above / Over
        m_price_gt = re.search(
            r'(?:price|cost|rate|sale[ _]price)\s*(?:is\s*)?(?:greater than|more than|above|over|exceeds?|>=|>)\s*\$?\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        ) or re.search(
            r'(?:greater than|more than|above|over|exceeds?|>=|>)\s*\$\s*([\d,]+(?:\.\d+)?)',
            user_msg,
        )
        if not m_price_gt and is_price_query:
            m_price_gt = re.search(
                r'(?:greater than|more than|above|over|exceeds?|>=|>)\s*\$?\s*([\d,]+(?:\.\d+)?)',
                user_msg,
            )

        if m_price_gt:
            target = float(m_price_gt.group(1).replace(",", ""))
            matched = _active_products_query(db).filter(Product.sale_price > target).order_by(desc(Product.sale_price)).all()
            if not matched:
                return f"🔍 **Price Query (> ${target:,.2f}):** No products priced above **${target:,.2f}**.\n\n👉 [Browse Inventory](/Inventory)"
            return format_products(matched, format_style, f"🏷️ **Products Priced Above ${target:,.2f} ({len(matched)} items):**")

    # 2D. Price Extremes: Cheapest / Most Expensive
    if any(k in user_msg for k in ["cheapest", "lowest price", "least expensive", "minimum price"]):
        prod = _active_products_query(db).order_by(asc(Product.sale_price)).first()
        if prod:
            return (
                f"🏷️ **Cheapest Product:** **{prod.name}**\n\n"
                f"• **Sale Price:** **${float(prod.sale_price):,.2f}** (Retail: ${float(prod.retail_price):,.2f})\n"
                f"• **Stock:** **{prod.quantity} units** | Category: *{prod.category or 'General'}*\n\n"
                f"👉 [View in Inventory](/Inventory) | [Create Invoice](/Invoices/Create)"
            )

    if any(k in user_msg for k in ["most expensive", "highest price", "costliest", "maximum price"]):
        prod = _active_products_query(db).order_by(desc(Product.sale_price)).first()
        if prod:
            return (
                f"💎 **Most Expensive Product:** **{prod.name}**\n\n"
                f"• **Sale Price:** **${float(prod.sale_price):,.2f}** (Retail: ${float(prod.retail_price):,.2f})\n"
                f"• **Stock:** **{prod.quantity} units** | Category: *{prod.category or 'General'}*\n\n"
                f"👉 [View in Inventory](/Inventory) | [Create Invoice](/Invoices/Create)"
            )

    # ------------------------------------------------------------------
    # PILLAR 3: 👥 CUSTOMER DATA & BALANCES
    # ------------------------------------------------------------------

    # 3A. Customer Balances / Unpaid Customers / Receivables
    if any(k in user_msg for k in ["customer balance", "balances", "who owes", "unpaid customer", "receivable", "debt"]):
        unpaid_map = {name: c for name, c in customers_map.items() if c["unpaid"] > 0}
        if not unpaid_map:
            return "✅ **Customer Balances Clear:** No customers have outstanding balances. All accounts are settled!\n\n👉 [View Invoices](/Invoices)"
        return format_customer_list(unpaid_map)

    # 3B. Customer Directory / All Customers
    if any(k in user_msg for k in ["customer", "customers", "client", "clients"]):
        return format_customer_list(customers_map)

    # ------------------------------------------------------------------
    # PILLAR 4: 🧾 INVOICES & SALES
    # ------------------------------------------------------------------

    # 4A. Sales Totals & Executive Summary
    if any(k in user_msg for k in ["total sales", "total revenue", "sales summary", "revenue", "turnover", "how much sales", "sales report", "sales performance"]):
        return format_sales_summary(all_invoices)

    # 4B. Status-filtered Invoices (Unpaid vs Paid)
    is_unpaid_intent = (
        any(k in user_msg for k in ["unpaid invoice", "pending invoice", "due invoice", "unpaid invoices", "outstanding invoice"])
        or (re.search(r'\b(unpaid|pending|due|outstanding)\b', user_msg) and re.search(r'\binvoices?\b', user_msg))
        or user_msg.strip() in ["unpaid", "unpaid invoices", "pending", "pending invoices"]
    )
    if is_unpaid_intent:
        unpaid_invs = [inv for inv in all_invoices if (inv.status or "").lower() != "paid"]
        if not unpaid_invs:
            return "✅ **No Unpaid Invoices:** All invoices in the system have been fully paid!\n\n👉 [Create New Invoice](/Invoices/Create)"
        return format_invoices(unpaid_invs, format_style, f"⏳ **Outstanding / Unpaid Invoices ({len(unpaid_invs)}):**")

    is_paid_intent = (
        any(k in user_msg for k in ["paid invoice", "paid invoices", "settled invoice", "completed invoice"])
        or (re.search(r'\bpaid\b', user_msg) and re.search(r'\binvoices?\b', user_msg) and 'unpaid' not in user_msg)
        or user_msg.strip() in ["paid", "paid invoices", "settled", "settled invoices"]
    )
    if is_paid_intent:
        paid_invs = [inv for inv in all_invoices if (inv.status or "").lower() == "paid"]
        if not paid_invs:
            return "🧾 **No Paid Invoices:** No paid invoices found.\n\n👉 [Invoices List](/Invoices)"
        return format_invoices(paid_invs, format_style, f"✅ **Paid Invoices ({len(paid_invs)}):**")

    # 4C. General Recent Invoices
    if any(k in user_msg for k in ["invoice", "invoices", "recent transactions", "billing", "orders"]):
        recent_invs = all_invoices[:10]
        return format_invoices(recent_invs, format_style, f"🧾 **Recent Invoices ({len(recent_invs)}):**")

    # ------------------------------------------------------------------
    # CATEGORIES & SUPPLIERS
    # ------------------------------------------------------------------

    # Categories
    if any(k in user_msg for k in ["category", "categories"]):
        # Check if user mentioned a specific category
        categories = sorted(list({p.category for p in all_products if p.category}))
        for cat in categories:
            if cat.lower() in user_msg:
                matched_prods = [p for p in all_products if (p.category or "").lower() == cat.lower()]
                return format_products(matched_prods, format_style, f"🏷️ **Products in Category: {cat} ({len(matched_prods)})**")

        # List all categories
        cat_counts = {}
        for p in all_products:
            c = p.category or "General"
            cat_counts[c] = cat_counts.get(c, 0) + 1

        lines = [
            f"🏷️ **Product Categories ({len(cat_counts)})**\n",
            "| Category Name | Products Count |",
            "|---|---|",
        ]
        for c_name, count in cat_counts.items():
            lines.append(f"| **{c_name}** | {count} item(s) |")
        lines.append("\n👉 [View Inventory by Category](/Inventory)")
        return "\n".join(lines)

    # Suppliers
    if any(k in user_msg for k in ["supplier", "suppliers", "vendor", "vendors"]):
        if not all_suppliers:
            return "ℹ️ **Suppliers:** No suppliers registered yet."
        lines = [
            f"🏭 **Registered Suppliers ({len(all_suppliers)})**\n",
            "| Supplier Name | Contact Email | Phone |",
            "|---|---|---|",
        ]
        for s in all_suppliers:
            lines.append(f"| **{s.name}** | `{s.email or 'N/A'}` | {s.phone or 'N/A'} |")
        lines.append("\n👉 [Manage Suppliers](/Suppliers)")
        return "\n".join(lines)

    # All Products Catalog
    if any(k in user_msg for k in ["all products", "get all products", "show all products", "list products", "catalog", "catalogue", "inventory"]):
        return format_products(all_products, format_style)

    # Partial word search across product name & description
    matched = [
        p for p in all_products
        if any(word in p.name.lower() or word in (p.category or "").lower() for word in user_msg.split() if len(word) > 2)
    ]
    if matched:
        return format_products(matched, format_style, f"🔍 **Matching Search Results ({len(matched)}):**")

    # ------------------------------------------------------------------
    # STRUCTURED ACTIONABLE FALLBACK
    # ------------------------------------------------------------------
    return (
        f"👋 I received your request: *\"{raw_msg}\"*\n\n"
        "Here are quick queries you can run right now:\n\n"
        "• **📦 Inventory & Stock:** *\"Show low stock items\"* | *\"Stock of Clock\"* | *\"Stock < 20\"*\n"
        "• **💰 Pricing & Catalog:** *\"Products with price under $3000\"* | *\"Which product is cheapest?\"*\n"
        "• **👥 Customer Data:** *\"Customer balances\"* | *\"Who is Ahmad?\"* | *\"List all customers\"*\n"
        "• **🧾 Invoices & Sales:** *\"Total sales summary\"* | *\"Show unpaid invoices\"* | *\"Invoice #25\"*\n\n"
        "👉 [Go to Dashboard](/Home) | [Inventory](/Inventory) | [Invoices](/Invoices)"
    )


# ======================================================================
# API ENDPOINT
# ======================================================================

@router.post("/chat", response_model=dict)
def chat_endpoint(
    payload: dict,
    db: Session = Depends(get_db),
    current_principal: User | ShopifySessionPrincipal = Depends(get_chat_principal),
):
    """AI Assistant endpoint with semantic cache, Gemini LLM, NLP fallback and full audit logging."""
    raw_msg  = (payload.get("message") or "").strip()
    user_msg = raw_msg.lower()

    if not user_msg:
        return {"content": "Please enter a question or select a suggested topic."}

    t_start = time.time()

    # ── Detect query intent label for audit log ───────────────────────────
    def _detect_action(msg: str) -> str:
        m = msg.lower()
        if any(k in m for k in ["buy", "purchase", "checkout", "cart", "order"]):
            return "COMMERCE_CHECKOUT"
        if any(k in m for k in ["sync", "synchronize", "synchronise", "reconcile", "shopify"]):
            return "COMMERCE_SYNC"
        if any(k in m for k in ["need something", "looking for", "recommend", "waterproof", "semantic", "suggest"]):
            return "SEMANTIC_SEARCH"
        if any(k in m for k in ["stock", "quantity", "qty", "units", "inventory", "low stock"]):
            return "INVENTORY_QUERY"
        if any(k in m for k in ["price", "cost", "rate", "sale price", "retail"]):
            return "PRICE_QUERY"
        if any(k in m for k in ["invoice", "billing", "payment", "paid", "unpaid"]):
            return "INVOICE_QUERY"
        if any(k in m for k in ["customer", "client", "balance", "who owes", "profile"]):
            return "CUSTOMER_QUERY"
        if any(k in m for k in ["supplier", "vendor"]):
            return "SUPPLIER_QUERY"
        if any(k in m for k in ["sales", "revenue", "turnover", "summary"]):
            return "ANALYTICS_QUERY"
        return "GENERAL_QUERY"

    action   = _detect_action(raw_msg)
    mcp_tool = None

    _TOOL_MAP = {
        "COMMERCE_CHECKOUT": "execute_preconfigured_order",
        "COMMERCE_SYNC":     "sync_erp_to_shopify",
        "SEMANTIC_SEARCH":   "semantic_product_search",
        "INVENTORY_QUERY":   "inventory_tool",
        "PRICE_QUERY":       "inventory_tool",
        "INVOICE_QUERY":     "invoice_tool",
        "CUSTOMER_QUERY":    "customer_tool",
        "SUPPLIER_QUERY":    "supplier_tool",
        "ANALYTICS_QUERY":   "sales_analytics_tool",
        "GENERAL_QUERY":     None,
    }
    mcp_tool = _TOOL_MAP.get(action)

    is_transactional_or_live = action in ("COMMERCE_CHECKOUT", "COMMERCE_SYNC", "SEMANTIC_SEARCH")

    # ── STEP 1: Semantic cache check (bypassed for mutable commerce flows) ─
    if not is_transactional_or_live:
        ai_audit_service.ensure_fresh_cache(_compute_data_version(db))
        cache_res = ai_audit_service.cache_lookup(raw_msg, action=action)
        if cache_res.hit:
            latency_ms = int((time.time() - t_start) * 1000)
            tool_to_log = cache_res.mcp_tool or mcp_tool
            action_to_log = cache_res.action or action
            ai_audit_service.log_interaction(
                query=raw_msg,
                action=action_to_log,
                mcp_tool=tool_to_log,
                engine="cache",
                input_tokens=0,
                output_tokens=0,
                cached_tokens=0,
                cost_usd=0.0,
                latency_ms=latency_ms,
                cache_status="HIT",
            )
            return {"content": cache_res.response, "cache_status": "HIT"}

    # ── STEP 2: Gemini + Live MCP Function-Calling Bridge ─────────────────
    gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if gemini_key and os.getenv("TESTING") != "True" and MCPClientWrapper.is_available():
        try:
            ai_reply, tool_calls_log, usage = gemini_service.generate_response_sync(
                raw_msg, api_key=gemini_key
            )
            if ai_reply:
                latency_ms = int((time.time() - t_start) * 1000)
                used_tool = tool_calls_log[-1]["name"] if tool_calls_log else mcp_tool
                if not is_transactional_or_live:
                    ai_audit_service.cache_store(raw_msg, ai_reply, action=action, mcp_tool=used_tool)
                ai_audit_service.log_interaction(
                    query=raw_msg,
                    action=action,
                    mcp_tool=used_tool,
                    engine="gemini",
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    cached_tokens=usage["cached_tokens"],
                    cost_usd=usage["cost_usd"],
                    latency_ms=latency_ms,
                    cache_status="MISS",
                )
                return {
                    "content": ai_reply,
                    "cache_status": "MISS",
                    "tool_calls": tool_calls_log,
                }
        except Exception as e:
            print(f"⚠️ Gemini + MCP call failed: {e}. Falling back.")

    # ── STEP 3: Direct MCP Server Commerce Dispatcher (offline / fallback) ─
    if is_transactional_or_live and os.getenv("TESTING") != "True" and MCPClientWrapper.is_available():
        try:
            mcp_res = MCPClientWrapper.call_chat_sync(raw_msg)
            formatted = _format_mcp_commerce_response(mcp_res)
            if formatted:
                latency_ms = int((time.time() - t_start) * 1000)
                ai_audit_service.log_interaction(
                    query=raw_msg,
                    action=action,
                    mcp_tool=mcp_tool,
                    engine="mcp_bridge",
                    input_tokens=0,
                    output_tokens=0,
                    cached_tokens=0,
                    cost_usd=0.0,
                    latency_ms=latency_ms,
                    cache_status="MISS",
                )
                return {"content": formatted, "cache_status": "MISS"}
        except Exception as e:
            print(f"⚠️ Direct MCP chat call failed: {e}. Falling back.")

    # ── STEP 4: Legacy Gemini DB prompt fallback ───────────────────────────
    if gemini_key:
        try:
            ai_reply, usage = call_gemini_llm(raw_msg, db, gemini_key)
            if ai_reply:
                latency_ms = int((time.time() - t_start) * 1000)
                if not is_transactional_or_live:
                    ai_audit_service.cache_store(raw_msg, ai_reply, action=action, mcp_tool=mcp_tool)
                ai_audit_service.log_interaction(
                    query=raw_msg,
                    action=action,
                    mcp_tool=mcp_tool,
                    engine="gemini",
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    cached_tokens=usage["cached_tokens"],
                    cost_usd=usage["cost_usd"],
                    latency_ms=latency_ms,
                    cache_status="MISS",
                )
                return {"content": ai_reply, "cache_status": "MISS"}
        except Exception as e:
            print(f"⚠️ Gemini API call failed: {e}. Falling back to smart query engine.")

    # ── STEP 5: Local NLP fallback ────────────────────────────────────────
    format_style  = detect_format_preference(user_msg)
    response_text = smart_local_query_engine(user_msg, raw_msg, format_style, db)
    latency_ms    = int((time.time() - t_start) * 1000)
    if not is_transactional_or_live:
        ai_audit_service.cache_store(raw_msg, response_text, action=action, mcp_tool=mcp_tool)
    ai_audit_service.log_interaction(
        query=raw_msg,
        action=action,
        mcp_tool=mcp_tool,
        engine="local_nlp",
        input_tokens=0,
        output_tokens=0,
        cached_tokens=0,
        cost_usd=0.0,
        latency_ms=latency_ms,
        cache_status="MISS",
    )
    return {"content": response_text, "cache_status": "MISS"}


def _format_mcp_commerce_response(res: dict) -> str | None:
    """Format raw JSON returned by MCP Server into readable Markdown for ChatMessage."""
    if not isinstance(res, dict):
        return None
    if res.get("success") is False and res.get("error"):
        return f"⚠️ **Commerce Bridge Error:** {res['error']}"

    if res.get("invoice_url"):
        inv_id = res.get("erp_invoice_id")
        inv_line = f"| **ERP Invoice** | `#{inv_id}` ({res.get('erp_invoice_status', 'unpaid')}) |\n" if inv_id else ""
        return (
            f"✅ **Order Ready for Checkout!**\n\n"
            f"| Detail | Value |\n|---|---|\n"
            f"| **Draft Order** | `{res.get('draft_order_name') or res.get('draft_order_id')}` |\n"
            f"| **Total Price** | **${res.get('total_price', '0.00')}** |\n"
            f"{inv_line}"
            f"| **Quantity** | {res.get('quantity', 1)} |\n\n"
            f"👉 [Complete Checkout on Shopify]({res['invoice_url']})"
        )

    if "cart" in res and isinstance(res["cart"], dict):
        cart = res["cart"]
        items = cart.get("items") or []
        if not items:
            return "🛒 **Your shopping cart is empty.**"
        lines = [
            f"🛒 **Shopping Cart ({cart.get('total_items', 0)} items — Subtotal: ${float(cart.get('subtotal', 0)):,.2f})**\n",
            "| Item | SKU | Qty | Price | Variant ID |",
            "|---|---|---|---|---|",
        ]
        for it in items:
            lines.append(
                f"| **{it.get('name')}** | `{it.get('sku')}` | {it.get('quantity')} | "
                f"${float(it.get('price', 0)):,.2f} | `{it.get('variant_id')}` |"
            )
        lines.append("\nSay **\"checkout my cart\"** to generate your Shopify checkout URL & ERP invoice.")
        return "\n".join(lines)

    if "matches" in res:
        matches = res.get("matches") or []
        if not matches:
            return "🔍 No matching products found."
        lines = [
            f"🎯 **Semantic Product Matches ({len(matches)})** *(via `{res.get('embedding_provider', 'vector')}`)*\n",
            "| Product | Stock | Price | Variant ID | Score |",
            "|---|---|---|---|---|",
        ]
        for m in matches:
            lines.append(
                f"| **{m.get('name')}** | {m.get('stock', 0)} | "
                f"${float(m.get('price', 0)):,.2f} | `{m.get('variant_id') or 'Sync needed'}` | "
                f"{m.get('similarity_score')} |"
            )
        return "\n".join(lines)

    if "created_invoices_count" in res:
        return (
            f"🧾 **Shopify Order Reconciliation Completed**\n\n"
            f"• **Orders Inspected:** {res.get('orders_inspected', 0)}\n"
            f"• **New Storefront Invoices Created:** {res.get('created_invoices_count', 0)}\n"
            f"• **Invoices Marked Paid:** {res.get('marked_paid_count', 0)}\n"
            f"• **Cancelled / Restored:** {res.get('cancelled_count', 0)}"
        )

    if "profile" in res and isinstance(res["profile"], dict):
        prof = res["profile"]
        addr = prof.get("shipping_address") or {}
        return (
            f"👤 **Preconfigured Checkout Profile (`{prof.get('customer_id')}`)**\n\n"
            f"• **Name:** {prof.get('name', 'Customer')}\n"
            f"• **Email:** `{prof.get('email')}`\n"
            f"• **Shipping:** {addr.get('address1', '')}, {addr.get('city', '')}, "
            f"{addr.get('province', '')} {addr.get('zip', '')} ({addr.get('country', '')})"
        )

    if "created_count" in res and ("updated_price_count" in res or "updated_count" in res):
        return (
            f"🔄 **Catalog Sync Completed**\n\n"
            f"• **Created:** {res.get('created_count', 0)}\n"
            f"• **Updated Prices/Records:** {res.get('updated_price_count', res.get('updated_count', 0))}\n"
            f"• **Updated Stock:** {res.get('updated_stock_count', 0)}\n"
            f"• **Unchanged:** {res.get('unchanged_count', 0)}"
        )

    if "products" in res and res.get("action") in ("list_products", "search_products"):
        prods = res.get("products") or []
        lines = [
            f"🛍️ **Shopify Store Catalog ({len(prods)})**\n",
            "| Title | Stock | SKU | Price |",
            "|---|---|---|---|",
        ]
        for p in prods[:20]:
            v = (p.get("variants") or [{}])[0]
            lines.append(
                f"| **{p.get('title')}** | {p.get('total_inventory', 0)} | "
                f"`{v.get('sku') or 'N/A'}` | ${v.get('price', '0.00')} |"
            )
        return "\n".join(lines)

    return None
