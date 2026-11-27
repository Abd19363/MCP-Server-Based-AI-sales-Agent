# backend/app/services/gemini_service.py
"""Gemini AI integration with function calling.

The service loads the Gemini API key and model from the environment, builds function
schemas from the MCP tool list, and runs the Gemini function‑calling loop.  It
returns a natural‑language response and a log of any tool calls that were made.
"""

import json
import os
from typing import Any, Dict, List, Tuple

import google.generativeai as genai
from pydantic import BaseSettings

from .mcp_client import MCPClientWrapper


class Settings(BaseSettings):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-1.5-flash"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()

genai.configure(api_key=settings.gemini_api_key)
model = genai.GenerativeModel(settings.gemini_model)


def _tool_to_function(tool: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": tool["name"],
        "description": tool.get("description", ""),
        "parameters": tool.get(
            "input_schema",
            {"type": "object", "properties": {}, "required": []},
        ),
    }


async def _invoke_mcp_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return await MCPClientWrapper.call_tool(name, args)


async def generate_response(
    user_message: str,
) -> Tuple[str, List[Dict[str, Any]]]:
    tools = await MCPClientWrapper.list_tools()
    functions = [_tool_to_function(t) for t in tools]
    messages: List[Dict[str, Any]] = [{"role": "user", "parts": [user_message]}]
    tool_calls_log: List[Dict[str, Any]] = []
    for _ in range(5):
        response = await model.generate_content_async(
            messages,
            generation_config={"temperature": 0.2},
            tools=functions,
        )
        candidate = response.candidates[0]
        finish = candidate.finish_reason
        if finish == "STOP":
            text = candidate.content.parts[0].text if candidate.content.parts else ""
            return text, tool_calls_log
        if finish == "TOOL_CALL":
            tool_call = candidate.content.parts[0].function_call
            fn_name = tool_call.name
            fn_args = json.loads(tool_call.args)
            tool_calls_log.append({"name": fn_name, "arguments": fn_args})
            result_payload = await _invoke_mcp_tool(fn_name, fn_args)
            messages.append({
                "role": "assistant",
                "parts": [
                    {
                        "functionResponse": {
                            "name": fn_name,
                            "response": json.dumps(result_payload),
                        }
                    }
                ],
            })
            continue
        break
    return "", tool_calls_log

