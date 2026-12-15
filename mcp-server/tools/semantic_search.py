"""Semantic Merchandising (RAG / Vector Similarity Search) MCP Tool."""

import re
from typing import Any, Dict, List

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.embeddings import cosine_similarity, embed_text
from services.erp_client import erp_client, ERPClientError
from services.shopify_client import ShopifyClient


def register_semantic_search_tools(mcp: FastMCP) -> None:
    """Register semantic product search tool with the FastMCP instance."""
    mcp.tool(
        name="semantic_product_search",
        description=(
            "Perform vector-similarity semantic search over product names and descriptions "
            "using text embeddings. Resolves conceptual natural-language shopping queries "
            "(e.g. 'I need something waterproof for a muddy mountain music festival')."
        ),
    )(semantic_product_search)


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").strip()


async def _collect_catalog_items(source: str) -> List[Dict[str, Any]]:
    """Gather normalized product records merged across ERP and Shopify."""
    items: List[Dict[str, Any]] = []
    src_norm = source.strip().lower()

    erp_stock: Dict[str, Dict[str, Any]] = {}
    if src_norm in ("all", "erp"):
        try:
            erp_stock = await erp_client.get_warehouse_stock()
        except ERPClientError:
            erp_stock = {}

    erp_by_spid = {
        int(v["shopify_product_id"]): v
        for v in erp_stock.values()
        if v.get("shopify_product_id") is not None
    }
    erp_by_sku = {sku.lower(): v for sku, v in erp_stock.items()}
    erp_by_name = {
        (v.get("name") or "").strip().lower(): v
        for v in erp_stock.values()
        if (v.get("name") or "").strip()
    }
    seen_erp_ids: set[int] = set()
    seen_names: set[str] = set()

    if src_norm in ("all", "shopify"):
        client = ShopifyClient()
        try:
            res = await client.get("/products.json", params={"limit": 100})
            for p in res.get("products", []):
                title = p.get("title") or ""
                desc = _strip_html(p.get("body_html") or "")
                variants = p.get("variants") or []
                first_v = variants[0] if variants else {}
                sku = str(first_v.get("sku") or f"SHOPIFY-{p.get('id')}")
                spid = p.get("id")

                erp_match = (
                    (erp_by_spid.get(int(spid)) if spid is not None else None)
                    or erp_by_sku.get(sku.lower())
                    or erp_by_name.get(title.strip().lower())
                )
                if erp_match and erp_match.get("product_id") is not None:
                    seen_erp_ids.add(int(erp_match["product_id"]))
                if title.strip():
                    seen_names.add(title.strip().lower())

                items.append(
                    {
                        "source": "shopify+erp" if erp_match else "shopify",
                        "id": p.get("id"),
                        "erp_product_id": erp_match.get("product_id") if erp_match else None,
                        "variant_id": first_v.get("id"),
                        "sku": (erp_match.get("sku") if erp_match else None) or sku,
                        "name": title,
                        "category": (p.get("product_type") or (erp_match.get("category") if erp_match else "") or ""),
                        "description": desc or (erp_match.get("desc") if erp_match else "") or "",
                        "price": float(first_v.get("price") or (erp_match.get("price") if erp_match else 0.0)),
                        "stock": (
                            int(erp_match.get("stock", 0))
                            if erp_match
                            else sum(int(v.get("inventory_quantity") or 0) for v in variants)
                        ),
                    }
                )
        except Exception:
            pass
        finally:
            await client.close()

    if src_norm in ("all", "erp"):
        for sku, item in erp_stock.items():
            pid = item.get("product_id")
            name = item.get("name") or sku
            if src_norm == "all" and (
                (pid is not None and int(pid) in seen_erp_ids)
                or name.strip().lower() in seen_names
            ):
                continue
            items.append(
                {
                    "source": "erp",
                    "id": pid,
                    "erp_product_id": pid,
                    "variant_id": item.get("shopify_variant_id"),
                    "sku": sku,
                    "name": name,
                    "category": item.get("category") or "",
                    "description": item.get("desc") or "",
                    "price": float(item.get("price") or 0.0),
                    "stock": int(item.get("stock") or 0),
                }
            )

    return items


async def semantic_product_search(
    natural_language_query: str,
    top_k: int = 5,
    source: str = "all",
) -> Dict[str, Any]:
    """Search products using text embeddings and cosine vector similarity."""
    query = (natural_language_query or "").strip()
    if not query:
        return {
            "success": False,
            "error": "Argument 'natural_language_query' must not be empty.",
        }

    catalog = await _collect_catalog_items(source)
    if not catalog:
        return {
            "success": True,
            "query": query,
            "matches": [],
            "message": "No catalog items available to search.",
        }

    query_vec, provider = await embed_text(query)
    scored: List[Dict[str, Any]] = []

    for item in catalog:
        doc_text = f"{item['name']}. {item['category']}. {item['description']}".strip()
        doc_vec, _ = await embed_text(doc_text)
        score = cosine_similarity(query_vec, doc_vec)
        scored.append({**item, "similarity_score": round(score, 4)})

    scored.sort(key=lambda x: x["similarity_score"], reverse=True)
    results = scored[: max(1, top_k)]

    return {
        "success": True,
        "query": query,
        "embedding_provider": provider,
        "total_candidates": len(catalog),
        "matches": results,
    }
