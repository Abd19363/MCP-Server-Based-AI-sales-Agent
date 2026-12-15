import hashlib
import json
import os
from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.core.dependencies import require_admin as verify_admin_user
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["admin"])

# Canonical audit log produced by ai_audit_service
AUDIT_LOG_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "logs", "ai_audit.log")
)


def _entry_id_for_line(raw_line: str) -> str:
    return hashlib.sha256(raw_line.strip().encode("utf-8")).hexdigest()[:16]


@router.get("/audit-log", response_model=list[dict])
def get_audit_log(
    action: str | None      = Query(None, description="Filter by action, e.g. INVENTORY_QUERY"),
    engine: str | None      = Query(None, description="Filter by engine: gemini | local_nlp | cache"),
    cache_status: str | None = Query(None, description="HIT or MISS"),
    mcp_tool: str | None    = Query(None, description="Filter by MCP tool name"),
    limit: int              = Query(200, ge=1, le=2000, description="Max entries (newest first)"),
    current_user: User      = Depends(verify_admin_user),
):
    """
    Return MCP Server audit log entries as a JSON list (newest first).
    Admin-only. Supports optional server-side filters.
    """
    if not os.path.exists(AUDIT_LOG_PATH):
        return []

    try:
        with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
            entries = []
            for line in f:
                stripped = line.strip()
                if not stripped:
                    continue
                item = json.loads(stripped)
                item["entry_id"] = _entry_id_for_line(stripped)
                entries.append(item)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

    # Apply optional filters
    if action:
        entries = [e for e in entries if e.get("action", "").upper() == action.upper()]
    if engine:
        entries = [e for e in entries if e.get("engine", "").lower() == engine.lower()]
    if cache_status:
        entries = [e for e in entries if e.get("cache_status", "").upper() == cache_status.upper()]
    if mcp_tool:
        entries = [e for e in entries if e.get("mcp_tool", "").lower() == mcp_tool.lower()]

    # Newest first, then cap at `limit`
    return list(reversed(entries))[:limit]


@router.delete("/audit-log/{entry_id}")
def delete_audit_log_entry(
    entry_id: str,
    current_user: User = Depends(verify_admin_user),
):
    """Delete a single audit log entry by its `entry_id`. Admin-only."""
    if not os.path.exists(AUDIT_LOG_PATH):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit log entry not found")

    try:
        with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

    remaining = []
    deleted = False
    for line in lines:
        if not deleted and _entry_id_for_line(line) == entry_id:
            deleted = True
            continue
        remaining.append(line)

    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit log entry not found")

    try:
        with open(AUDIT_LOG_PATH, "w", encoding="utf-8") as f:
            if remaining:
                f.write("\n".join(remaining) + "\n")
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

    return {"deleted": True, "entry_id": entry_id}
