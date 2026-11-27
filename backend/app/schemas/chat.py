# app/schemas/chat.py
"""Pydantic models for the chat endpoint.

The client sends a free‑form ``message``.  The response includes the final ``response``
string and, optionally, a list of ``tool_calls`` that were performed during the
conversation.
"""

from typing import List, Optional, Dict, Any

from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str


class ToolCallLog(BaseModel):
    name: str
    arguments: Dict[str, Any]


class ChatResponse(BaseModel):
    response: str
    tool_calls: Optional[List[ToolCallLog]] = None

