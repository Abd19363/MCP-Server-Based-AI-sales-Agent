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
    """Gather normalized product records from ERP, Shopify, or both."""
    items: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    src_norm = source.strip().lower()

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
                items.append(
                    {
                        "source": "shopify",
                        "id": p.get("id"),
                        "variant_id": first_v.get("id"),
                        "sku": sku,
                        "name": title,
                        "category": p.get("product_type") or "",
                        "description": desc,
                        "price": float(first_v.get("price") or 0.0),
                        "stock": sum(int(v.get("inventory_quantity") or 0) for v in variants),
                    }
                )
                seen_keys.add(title.strip().lower())
        except Exception:
            pass
        finally:
            await client.close()

    if src_norm in ("all", "erp"):
        try:
            erp_stock = await erp_client.get_warehouse_stock()
            for sku, item in erp_stock.items():
                name = item.get("name") or sku
                if src_norm == "all" and name.strip().lower() in seen_keys:
                    continue
                items.append(
                    {
                        "source": "erp",
                        "id": item.get("product_id"),
                        "variant_id": None,
                        "sku": sku,
                        "name": name,
                        "category": item.get("category") or "",
                        "description": item.get("desc") or "",
                        "price": float(item.get("price") or 0.0),
                        "stock": int(item.get("stock") or 0),
                    }
                )
        except ERPClientError:
            pass

    return items


async def semantic_product_search(
    natural_language_query: str,
    top_k: int = 5,
    source: str = "all",
) -> Dict[str, Any]:
    """Search products using text embeddings and cosine vector similarity.

    Args:
        natural_language_query: Raw conceptual or descriptive user query.
        top_k: Maximum number of top-matching products to return (default: 5).
        source: Catalog source to search ('all', 'erp', or 'shopify').
    """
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

