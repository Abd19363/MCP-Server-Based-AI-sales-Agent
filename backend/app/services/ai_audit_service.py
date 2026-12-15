"""
MCP Server & AI Audit Service with sentence-transformers/all-MiniLM-L6-v2 (384-dim)
=====================================================================================
Embedding Model:
  * Primary: sentence-transformers/all-MiniLM-L6-v2 (384 dimensions)
  * Local, CPU-optimized, zero external API latency, zero API costs, zero rate limits.
  * In-memory LRU embedding cache for sub-millisecond repeated lookups.
  * Deterministic 384-dim projection fallback if offline or unexpected error.

Vector Indexing & Semantic Cache:
  * Persistent storage in SQLite (`logs/query_cache.db`) with 384-dim binary float BLOBs.
  * In-memory Vector Index for real-time cosine similarity search.
  * Dual-Tier retrieval:
      Tier 1: O(1) Lexical/normalized hash match for exact identical queries.
      Tier 2: 384-dim Vector Cosine Similarity Search (threshold >= 0.72)
              with strict validation of numeric targets and intent actions.

Real-Time Audit Logging:
  * One structured JSONL record per query interaction appended to `logs/ai_audit.log`.
  * Logs: timestamp, query, action, mcp_tool, engine, input_tokens, output_tokens,
          cached_tokens, cost_usd, latency_ms, cache_status (HIT / MISS).
  * Real-time monitoring displayed on the Admin Portal "MCP Server Audit Log" page.
"""

from __future__ import annotations

import array
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

# ── Paths ──────────────────────────────────────────────────────────────────
_BASE_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "logs"))
os.makedirs(_BASE_DIR, exist_ok=True)

AUDIT_LOG_PATH = os.path.join(_BASE_DIR, "ai_audit.log")
CACHE_DB_PATH  = os.path.join(_BASE_DIR, "query_cache.db")

# ── Gemini 2.5 Flash pricing (USD per token) ───────────────────────────────
_INPUT_COST_PER_TOKEN    = 0.075   / 1_000_000   # $0.075 / 1M
_OUTPUT_COST_PER_TOKEN   = 0.30    / 1_000_000   # $0.30  / 1M
_CACHED_COST_PER_TOKEN   = 0.01875 / 1_000_000   # $0.01875 / 1M (75% off)

# ── Embedding Model Configuration ──────────────────────────────────────────
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384
SEMANTIC_SIMILARITY_THRESHOLD = 0.72  # Calibrated for all-MiniLM-L6-v2

# ── Timezone ───────────────────────────────────────────────────────────────
_PKT = timezone(timedelta(hours=5))

# ── File Logger ────────────────────────────────────────────────────────────
_logger = logging.getLogger("erp.ai_audit")
if not _logger.handlers:
    _h = logging.FileHandler(AUDIT_LOG_PATH, encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_h)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


# ── Cache Result Data Structure ───────────────────────────────────────────
class CacheResult(NamedTuple):
    response: Optional[str]
    hit: bool
    action: Optional[str] = None
    mcp_tool: Optional[str] = None
    similarity: float = 0.0


# ── In-Memory State for Vector Indexing & LRU Embedding Cache ─────────────
_st_model = None
_embedding_cache: Dict[str, array.array] = {}
_vector_index: List[Dict[str, Any]] = []
_index_loaded = False


def _get_sentence_transformer_model():
    """Lazily load sentence-transformers/all-MiniLM-L6-v2 (384-dim)."""
    global _st_model
    if _st_model is not None:
        return _st_model

    try:
        from sentence_transformers import SentenceTransformer
        _st_model = SentenceTransformer(EMBEDDING_MODEL_NAME)
        return _st_model
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════════════
# SECTION 1 — EMBEDDING GENERATION (all-MiniLM-L6-v2)
# ══════════════════════════════════════════════════════════════════════════

def _fallback_projection_embedding(text: str, dim: int = EMBEDDING_DIM) -> array.array:
    """
    Deterministic subword hash projection embedding for fallback use.
    Produces an L2-normalized 384-dim vector that captures n-gram patterns.
    """
    vec = [0.0] * dim
    words = re.findall(r"\w+", text.lower())
    for w in words:
        for gram in [w] + [w[i:i+3] for i in range(max(0, len(w) - 2))]:
            h = int(hashlib.md5(gram.encode()).hexdigest(), 16) % dim
            vec[h] += 1.0

    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return array.array('f', [x / norm for x in vec])


def get_query_embedding(text: str) -> array.array:
    """
    Generate an L2-normalized 384-dimensional semantic embedding vector for a query
    using `sentence-transformers/all-MiniLM-L6-v2`.
    Runs locally on CPU with in-memory caching.
    """
    clean_text = text.strip()
    cache_key = clean_text.lower()
    if cache_key in _embedding_cache:
        return _embedding_cache[cache_key]

    model = _get_sentence_transformer_model()
    if model is not None:
        try:
            vec_np = model.encode(clean_text, normalize_embeddings=True)
            norm_vals = array.array('f', vec_np.tolist())
            _embedding_cache[cache_key] = norm_vals
            return norm_vals
        except Exception:
            pass

    # Fallback deterministic 384-dim embedding
    norm_vals = _fallback_projection_embedding(clean_text, dim=EMBEDDING_DIM)
    _embedding_cache[cache_key] = norm_vals
    return norm_vals


def extract_numbers(text: str) -> set[str]:
    """Extract explicit numeric values from a query string for entity guard checks."""
    return set(re.findall(r'\b\d+(?:\.\d+)?\b', text))


# ══════════════════════════════════════════════════════════════════════════
# SECTION 2 — SQLITE STORAGE & VECTOR INDEXING
# ══════════════════════════════════════════════════════════════════════════

def _init_cache_db() -> sqlite3.Connection:
    """Initialize SQLite database with 384-dim semantic embedding schema."""
    conn = sqlite3.connect(CACHE_DB_PATH, check_same_thread=False, timeout=5)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS query_cache (
            fingerprint  TEXT PRIMARY KEY,
            query        TEXT NOT NULL,
            response     TEXT NOT NULL,
            action       TEXT,
            mcp_tool     TEXT,
            embedding    BLOB,
            hit_count    INTEGER DEFAULT 0,
            created_at   TEXT NOT NULL,
            last_hit_at  TEXT
        )
    """)

    cursor = conn.execute("PRAGMA table_info(query_cache)")
    cols = [row[1] for row in cursor.fetchall()]
    if "embedding" not in cols:
        conn.execute("ALTER TABLE query_cache ADD COLUMN embedding BLOB")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS cache_meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    conn.commit()
    return conn


def _ensure_vector_index_loaded() -> None:
    """Load cached query embeddings from SQLite into memory for sub-millisecond search."""
    global _index_loaded, _vector_index
    if _index_loaded:
        return

    try:
        conn = _init_cache_db()
        cursor = conn.execute(
            "SELECT fingerprint, query, response, action, mcp_tool, embedding FROM query_cache WHERE embedding IS NOT NULL"
        )
        loaded = []
        for fp, q, resp, action, tool, emb_blob in cursor.fetchall():
            if emb_blob:
                vec = array.array('f')
                vec.frombytes(emb_blob)
                # Only index matching dimension vectors (384-dim)
                if len(vec) == EMBEDDING_DIM:
                    loaded.append({
                        "fingerprint": fp,
                        "query":       q,
                        "response":    resp,
                        "action":      action,
                        "mcp_tool":    tool,
                        "vector":      vec,
                        "dim":         len(vec),
                        "numbers":     extract_numbers(q),
                    })
        _vector_index = loaded
        _index_loaded = True
        conn.close()
    except Exception:
        pass


def invalidate_cache() -> None:
    """Clear all cached semantic query entries from SQLite and memory."""
    global _index_loaded, _vector_index
    try:
        conn = _init_cache_db()
        conn.execute("DELETE FROM query_cache")
        conn.commit()
        conn.close()
    except Exception:
        pass
    _vector_index = []
    _index_loaded = True


def ensure_fresh_cache(data_version: str) -> None:
    """Invalidate semantic cache whenever live ERP data state changes."""
    global _index_loaded, _vector_index
    try:
        conn = _init_cache_db()
        row = conn.execute(
            "SELECT value FROM cache_meta WHERE key = 'data_version'"
        ).fetchone()
        stored_version = row[0] if row else None
        if stored_version != data_version:
            conn.execute("DELETE FROM query_cache")
            conn.execute(
                """
                INSERT INTO cache_meta (key, value) VALUES ('data_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (data_version,),
            )
            conn.commit()
            _vector_index = []
            _index_loaded = True
        conn.close()
    except Exception:
        pass


def _fingerprint(query: str) -> str:
    """Compute a normalised bag-of-words fingerprint for fast exact-intent match."""
    q = query.lower()
    q = re.sub(r"[^\w\s]", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    stop = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been",
        "give", "show", "tell", "me", "us", "i", "please", "can", "you",
        "what", "which", "how", "many", "do", "does", "get",
    }
    tokens = sorted(w for w in q.split() if w not in stop)
    normalised = " ".join(tokens)
    return hashlib.sha256(normalised.encode()).hexdigest()


# ══════════════════════════════════════════════════════════════════════════
# SECTION 3 — AGENTIC SEMANTIC CACHE LOOKUP & STORE
# ══════════════════════════════════════════════════════════════════════════

def cache_lookup(query: str, action: Optional[str] = None) -> CacheResult:
    """
    Search the Agentic Semantic Cache for an existing answer.

    Dual-tier retrieval:
      Tier 1: O(1) Lexical/Normalized Fingerprint Hash Match (0ms latency, sim=1.0)
      Tier 2: Real-time 384-dim Vector Cosine Similarity Search via all-MiniLM-L6-v2
              (threshold >= 0.72) with target numeric and action validation.

    Returns:
      CacheResult(response, hit, action, mcp_tool, similarity)
    """
    try:
        conn = _init_cache_db()
        fp = _fingerprint(query)

        # ── TIER 1: Exact / Normalized Hash Match ─────────────────────────
        row = conn.execute(
            "SELECT response, action, mcp_tool FROM query_cache WHERE fingerprint = ?",
            (fp,),
        ).fetchone()

        if row:
            now = datetime.now(_PKT).isoformat()
            conn.execute(
                "UPDATE query_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE fingerprint = ?",
                (now, fp),
            )
            conn.commit()
            conn.close()
            return CacheResult(
                response=row[0],
                hit=True,
                action=row[1],
                mcp_tool=row[2],
                similarity=1.0
            )

        # ── TIER 2: Semantic Vector Embedding Search (384-dim) ────────────
        _ensure_vector_index_loaded()
        if not _vector_index:
            conn.close()
            return CacheResult(response=None, hit=False, similarity=0.0)

        # Compute 384-dim embedding for incoming query
        q_vec = get_query_embedding(query)
        q_dim = len(q_vec)
        q_nums = extract_numbers(query)

        best_entry = None
        best_sim   = 0.0

        for entry in _vector_index:
            # Dimension match guard
            if entry["dim"] != q_dim:
                continue

            # Target numbers guard (e.g. stock=100 must not match stock=50)
            if q_nums != entry["numbers"]:
                continue

            # Action / Intent guard
            if action and entry["action"] and action != "GENERAL_QUERY" and entry["action"] != "GENERAL_QUERY":
                if action != entry["action"]:
                    continue

            # Cosine similarity (unit vectors -> dot product)
            sim = sum(a * b for a, b in zip(q_vec, entry["vector"]))
            if sim > best_sim:
                best_sim = sim
                best_entry = entry

        # Check semantic threshold
        if best_entry and best_sim >= SEMANTIC_SIMILARITY_THRESHOLD:
            now = datetime.now(_PKT).isoformat()
            conn.execute(
                "UPDATE query_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE fingerprint = ?",
                (now, best_entry["fingerprint"]),
            )
            conn.commit()
            conn.close()
            return CacheResult(
                response=best_entry["response"],
                hit=True,
                action=best_entry["action"],
                mcp_tool=best_entry["mcp_tool"],
                similarity=round(best_sim, 4),
            )

        conn.close()
        return CacheResult(response=None, hit=False, similarity=round(best_sim, 4))

    except Exception:
        return CacheResult(response=None, hit=False, similarity=0.0)


def cache_store(
    query: str,
    response: str,
    action: Optional[str] = None,
    mcp_tool: Optional[str] = None,
) -> None:
    """
    Store query, generated response, metadata, and normalized 384-dim vector
    into SQLite database and update in-memory Vector Index.
    """
    try:
        conn = _init_cache_db()
        fp = _fingerprint(query)
        now = datetime.now(_PKT).isoformat()

        # Generate 384-dim embedding vector via all-MiniLM-L6-v2
        vec = get_query_embedding(query)
        emb_blob = vec.tobytes()

        conn.execute(
            """
            INSERT INTO query_cache (fingerprint, query, response, action, mcp_tool, embedding, hit_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            ON CONFLICT(fingerprint) DO UPDATE SET
                response    = excluded.response,
                action      = excluded.action,
                mcp_tool    = excluded.mcp_tool,
                embedding   = excluded.embedding,
                created_at  = excluded.created_at,
                hit_count   = 0,
                last_hit_at = NULL
            """,
            (fp, query, response, action, mcp_tool, emb_blob, now),
        )
        conn.commit()
        conn.close()

        # Update in-memory vector index
        _ensure_vector_index_loaded()
        _vector_index[:] = [e for e in _vector_index if e["fingerprint"] != fp]
        _vector_index.append({
            "fingerprint": fp,
            "query":       query,
            "response":    response,
            "action":      action,
            "mcp_tool":    mcp_tool,
            "vector":      vec,
            "dim":         len(vec),
            "numbers":     extract_numbers(query),
        })

    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════
# SECTION 4 — COST COMPUTATION & AUDIT LOGGING
# ══════════════════════════════════════════════════════════════════════════

def compute_cost(
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    """Compute USD cost for Gemini 2.5 Flash token usage."""
    non_cached_input = max(0, input_tokens - cached_tokens)
    cost = (
        non_cached_input  * _INPUT_COST_PER_TOKEN
        + cached_tokens   * _CACHED_COST_PER_TOKEN
        + output_tokens   * _OUTPUT_COST_PER_TOKEN
    )
    return round(cost, 8)


def log_interaction(
    *,
    query: str,
    action: str,
    mcp_tool: Optional[str],
    engine: str,                    # "gemini" | "local_nlp" | "cache"
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
    cost_usd: float = 0.0,
    latency_ms: int = 0,
    cache_status: str = "MISS",     # "HIT" | "MISS" | "N/A"
) -> None:
    """Write one structured JSONL record to `logs/ai_audit.log`."""
    try:
        entry = {
            "timestamp":    datetime.now(_PKT).isoformat(),
            "query":        query,
            "action":       action,
            "mcp_tool":     mcp_tool or "—",
            "engine":       engine,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached_tokens,
            "cost_usd":     cost_usd,
            "latency_ms":   latency_ms,
            "cache_status": cache_status,
        }
        _logger.info(json.dumps(entry, ensure_ascii=False))
    except Exception:
        pass
