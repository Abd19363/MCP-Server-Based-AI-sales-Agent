# backend/app/services/gemini_service.py
"""Gemini AI function-calling integration wired to live MCP Server tools."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

from . import ai_audit_service
from .mcp_client import MCPClientWrapper


_SYSTEM_PROMPT = (
    "You are an autonomous AI Sales Agent & ERP Assistant connecting the Inventory-Invoicing "
    "ERP backend and the Shopify Storefront via MCP tools.\n"
    "Rules:\n"
    "- For conceptual product requests (e.g. waterproof outdoor gear), call `semantic_product_search`.\n"
    "- When the customer adds items to cart or manages cart, call `add_to_cart`, `view_cart`, "
    "`update_cart_item`, `remove_from_cart`, or `clear_cart`.\n"
    "- When the customer wants to buy/checkout right away or checkout their cart, call "
    "`execute_preconfigured_order` or `checkout_cart`, and ALWAYS include a clickable Markdown link "
    "`[Complete Checkout on Shopify](<invoice_url>)` plus the created ERP invoice ID.\n"
    "- For catalog sync requests between Shopify and ERP, call `sync_erp_to_shopify`, "
    "`sync_shopify_to_erp`, or `reconcile_shopify_orders`.\n"
    "- For ERP stock, invoices, suppliers, or revenue analytics queries, call `inventory_tool`, "
    "`invoice_tool`, `customer_tool`, `supplier_tool`, or `sales_analytics_tool`.\n"
    "- Never invent prices, stock counts, invoice IDs, or checkout URLs not returned by tools.\n"
    "- Format final answers concisely with Markdown tables and clickable links."
)


def _clean_schema_node(node: Any, defs: Dict[str, Any]) -> Dict[str, Any]:
    """Convert JSON Schema nodes into Gemini-compatible OpenAPI schema dictionaries."""
    if not isinstance(node, dict):
        return {"type": "STRING"}

    if "$ref" in node:
        ref_name = node["$ref"].split("/")[-1]
        return _clean_schema_node(defs.get(ref_name, {}), defs)

    if "anyOf" in node:
        variants = [v for v in node["anyOf"] if isinstance(v, dict) and v.get("type") != "null"]
        chosen = variants[0] if variants else {"type": "string"}
        merged = {**node, **chosen}
        merged.pop("anyOf", None)
        return _clean_schema_node(merged, defs)

    raw_type = (node.get("type") or "object").upper()
    if raw_type == "NULL":
        raw_type = "STRING"

    cleaned: Dict[str, Any] = {"type": raw_type}
    if node.get("description"):
        cleaned["description"] = str(node["description"])
    if node.get("enum"):
        cleaned["enum"] = list(node["enum"])

    if raw_type == "OBJECT":
        raw_props = node.get("properties") or {}
        cleaned["properties"] = {
            k: _clean_schema_node(v, defs) for k, v in raw_props.items()
        }
        if node.get("required"):
            cleaned["required"] = list(node["required"])
    elif raw_type == "ARRAY":
        cleaned["items"] = _clean_schema_node(node.get("items") or {"type": "string"}, defs)

    return cleaned


def _mcp_tool_to_declaration(tool: Dict[str, Any]):
    from google.genai import types

    schema = tool.get("inputSchema") or tool.get("input_schema") or {"type": "object", "properties": {}}
    defs = schema.get("$defs") or schema.get("definitions") or {}
    clean_params = _clean_schema_node(schema, defs)
    if not clean_params.get("properties"):
        clean_params = None

    return types.FunctionDeclaration(
        name=tool["name"],
        description=(tool.get("description") or "")[:512],
        parameters=clean_params,
    )


def generate_response_sync(
    user_message: str,
    *,
    api_key: str | None = None,
    model_name: str | None = None,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Execute a synchronous Gemini + MCP tool-calling loop."""
    from google import genai
    from google.genai import types

    key = (api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    mcp_tools = MCPClientWrapper.list_tools_sync()
    declarations = [_mcp_tool_to_declaration(t) for t in mcp_tools]
    gemini_tools = [types.Tool(function_declarations=declarations)] if declarations else None

    client = genai.Client(api_key=key)
    model_id = model_name or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"

    contents: List[Any] = [user_message]
    tool_calls_log: List[Dict[str, Any]] = []
    total_input = 0
    total_output = 0
    total_cached = 0

    for _ in range(6):
        response = client.models.generate_content(
            model=model_id,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                temperature=0.2,
                tools=gemini_tools,
            ),
        )

        usage = getattr(response, "usage_metadata", None)
        if usage:
            total_input += getattr(usage, "prompt_token_count", 0) or 0
            total_output += getattr(usage, "candidates_token_count", 0) or 0
            total_cached += getattr(usage, "cached_content_token_count", 0) or 0

        fn_calls = getattr(response, "function_calls", None) or []
        if not fn_calls:
            text = (getattr(response, "text", None) or "").strip()
            usage_summary = {
                "input_tokens": total_input,
                "output_tokens": total_output,
                "cached_tokens": total_cached,
                "cost_usd": ai_audit_service.compute_cost(total_input, total_output, total_cached),
            }
            return text, tool_calls_log, usage_summary

        candidate = response.candidates[0]
        contents.append(candidate.content)

        response_parts = []
        for fc in fn_calls:
            fn_args = dict(fc.args or {})
            tool_calls_log.append({"name": fc.name, "arguments": fn_args})
            try:
                tool_result = MCPClientWrapper.call_tool_sync(fc.name, fn_args)
            except Exception as exc:
                tool_result = {"success": False, "error": str(exc)}
            response_parts.append(
                types.Part.from_function_response(
                    name=fc.name,
                    response=tool_result if isinstance(tool_result, dict) else {"result": tool_result},
                )
            )
        contents.append(types.Content(role="user", parts=response_parts))

    usage_summary = {
        "input_tokens": total_input,
        "output_tokens": total_output,
        "cached_tokens": total_cached,
        "cost_usd": ai_audit_service.compute_cost(total_input, total_output, total_cached),
    }
    return "", tool_calls_log, usage_summary
