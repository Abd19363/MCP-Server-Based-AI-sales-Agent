"""Text embedding and vector similarity utilities for semantic merchandising.

Uses Google Gemini text embeddings when `GEMINI_API_KEY` is configured, and
falls back to a deterministic local dense vector embedding when offline or
unconfigured.
"""

import hashlib
import math
import re
from typing import Dict, List, Optional, Tuple

import httpx

from config import settings

# Semantic concept clusters used by the local dense fallback so conceptual
# queries resolve onto shared vector dimensions even without an external embedding API.
_CONCEPT_CLUSTERS: List[Tuple[str, ...]] = [
    ("waterproof", "water-resistant", "rain", "wet", "muddy", "mud", "goretex", "storm", "weather"),
    ("hiking", "trail", "mountain", "outdoor", "trekking", "festival", "camp", "camping", "adventure"),
    ("boots", "footwear", "shoes", "shoe", "foot", "sole", "boot"),
    ("jacket", "windbreaker", "coat", "outerwear", "windproof", "apparel", "wear", "clothing"),
    ("flask", "bottle", "hydration", "insulated", "thermal", "vacuum", "drink", "water", "container", "hot", "cold"),
    ("electronics", "tech", "gadget", "audio", "speaker", "clock", "watch", "time", "lamp", "light", "desk", "headlamp"),
    ("cooling", "fan", "fans", "air", "conditioner", "ac", "summer", "heat", "cool", "breeze", "ventilation"),
    ("vehicle", "bike", "motorbike", "motorcycle", "honda", "cd70", "ride", "commute", "transport"),
]

_EMBEDDING_CACHE: Dict[str, List[float]] = {}
_LOCAL_DIMS = 256


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _hash_to_index(token: str, dims: int) -> Tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % dims
    sign = 1.0 if ((val >> 8) & 1) == 0 else -1.0
    return idx, sign


def local_dense_embedding(text: str, dims: int = _LOCAL_DIMS) -> List[float]:
    """Generate a deterministic L2-normalized dense vector for `text`."""
    vec = [0.0] * dims
    cleaned = text.lower()
    tokens = re.findall(r"[a-z0-9\-]+", cleaned)
    if not tokens:
        return vec

    for tok in tokens:
        idx, sign = _hash_to_index(f"w:{tok}", dims)
        vec[idx] += sign * 1.0

        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                gram = tok[i : i + 3]
                g_idx, g_sign = _hash_to_index(f"g:{gram}", dims)
                vec[g_idx] += g_sign * 0.35

        for cluster_id, cluster in enumerate(_CONCEPT_CLUSTERS):
            if tok in cluster or any(c in tok for c in cluster if len(c) >= 4):
                c_idx, c_sign = _hash_to_index(f"concept:{cluster_id}", dims)
                vec[c_idx] += c_sign * 1.5

    return _l2_normalize(vec)


async def _gemini_embed(text: str) -> Optional[List[float]]:
    """Call Gemini Embeddings REST API if `gemini_api_key` is configured."""
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        return None

    for model in ("text-embedding-004", "gemini-embedding-001"):
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:embedContent?key={api_key}"
        )
        payload = {
            "model": f"models/{model}",
            "content": {"parts": [{"text": text}]},
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                values = resp.json().get("embedding", {}).get("values")
                if isinstance(values, list) and values:
                    return _l2_normalize([float(x) for x in values])
        except Exception:
            continue
    return None


async def embed_text(text: str) -> Tuple[List[float], str]:
    """Return `(embedding_vector, provider_name)` for `text` with caching."""
    cache_key = hashlib.sha256(
        f"{bool(settings.gemini_api_key)}:{text}".encode("utf-8")
    ).hexdigest()
    if cache_key in _EMBEDDING_CACHE:
        provider = "gemini" if settings.gemini_api_key.strip() else "local-dense"
        return _EMBEDDING_CACHE[cache_key], provider

    vec = await _gemini_embed(text)
    if vec is not None:
        _EMBEDDING_CACHE[cache_key] = vec
        return vec, "gemini"

    vec = local_dense_embedding(text)
    _EMBEDDING_CACHE[cache_key] = vec
    return vec, "local-dense"
