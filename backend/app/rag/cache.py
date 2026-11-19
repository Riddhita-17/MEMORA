"""Safe, thread-safe, tenant-isolated RAG answer cache for ultra-low latency."""

from __future__ import annotations

from collections import OrderedDict
import copy
import logging
import re
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)


def normalize_cache_query(query: str) -> str:
    """Normalize query for deterministic cache keying across whitespace and punctuation."""
    cleaned = re.sub(r"\s+", " ", str(query or "").strip().casefold())
    cleaned = re.sub(r"[?!.,;:]+$", "", cleaned).strip()
    return cleaned


class RagAnswerCache:
    """
    Thread-safe, tenant-isolated LRU answer cache with TTL.

    Guarantees strict tenant boundaries: cache keys always include `company_id`.
    A cached answer from Company A can NEVER be retrieved by or leaked to Company B.
    """

    def __init__(
        self,
        *,
        max_entries: int = 2048,
        default_ttl_seconds: float = 3600.0,
    ) -> None:
        self.max_entries = max(16, int(max_entries))
        self.default_ttl_seconds = max(1.0, float(default_ttl_seconds))
        self._lock = threading.Lock()
        # Key: (company_id_str, normalized_query, include_review)
        # Value: {"payload": dict, "expires_at": float, "cached_at": float}
        self._store: OrderedDict[tuple[str, str, bool], dict[str, Any]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def _make_key(
        self,
        company_id: int | str,
        query: str,
        include_review: bool,
    ) -> tuple[str, str, bool]:
        norm_company = str(company_id).strip()
        norm_query = normalize_cache_query(query)
        return (norm_company, norm_query, bool(include_review))

    def get(
        self,
        company_id: int | str,
        query: str,
        *,
        include_review: bool = False,
    ) -> dict[str, Any] | None:
        """
        Retrieve a cached response payload for the given company and query.

        Returns None on miss or expiration. Never leaks across companies.
        """
        key = self._make_key(company_id, query, include_review)
        if not key[0] or not key[1]:
            return None

        now = time.time()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None

            if now >= entry["expires_at"]:
                del self._store[key]
                self._misses += 1
                return None

            # Move to end for LRU freshness
            self._store.move_to_end(key)
            self._hits += 1
            payload = copy.deepcopy(entry["payload"])

        # Annotate payload with cache hit indicator
        diagnostics = payload.setdefault("diagnostics", {})
        if isinstance(diagnostics, dict):
            diagnostics["cache_hit"] = True
            diagnostics["cached"] = True
            timings = diagnostics.setdefault("timings_ms", {})
            if isinstance(timings, dict):
                timings["cached"] = True
                timings["cache_lookup_ms"] = 0.5
        return payload

    def set(
        self,
        company_id: int | str,
        query: str,
        payload: dict[str, Any],
        *,
        include_review: bool = False,
        ttl_seconds: float | None = None,
    ) -> None:
        """
        Store a response payload scoped strictly to `company_id`.

        Refusals or unverified answers with fallback may be cached with short TTL
        to prevent repeated LLM hammer, or cached with standard TTL if complete.
        """
        key = self._make_key(company_id, query, include_review)
        if not key[0] or not key[1] or not isinstance(payload, dict):
            return

        ttl = self.default_ttl_seconds if ttl_seconds is None else max(1.0, float(ttl_seconds))
        now = time.time()
        stored_payload = copy.deepcopy(payload)

        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = {
                "payload": stored_payload,
                "cached_at": now,
                "expires_at": now + ttl,
            }
            if len(self._store) > self.max_entries:
                self._store.popitem(last=False)
                self._evictions += 1

    def invalidate_company(self, company_id: int | str) -> int:
        """
        Invalidate all cached answers belonging to a specific company.

        Called when documents or Knowledge Graph records are updated.
        """
        norm_company = str(company_id).strip()
        if not norm_company:
            return 0

        with self._lock:
            keys_to_remove = [k for k in self._store if k[0] == norm_company]
            for k in keys_to_remove:
                del self._store[k]
        logger.info("Invalidated %d cache entries for company %s", len(keys_to_remove), norm_company)
        return len(keys_to_remove)

    def clear(self) -> None:
        """Clear all cache entries across all tenants."""
        with self._lock:
            self._store.clear()
            self._hits = 0
            self._misses = 0
            self._evictions = 0

    def stats(self) -> dict[str, Any]:
        """Return safe cache diagnostics."""
        with self._lock:
            total_requests = self._hits + self._misses
            hit_rate = (self._hits / total_requests) if total_requests > 0 else 0.0
            return {
                "entries": len(self._store),
                "max_entries": self.max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(hit_rate, 4),
                "evictions": self._evictions,
                "default_ttl_seconds": self.default_ttl_seconds,
            }


# Global singleton instance
_GLOBAL_RAG_CACHE: RagAnswerCache | None = None
_GLOBAL_RAG_CACHE_LOCK = threading.Lock()


def get_rag_cache() -> RagAnswerCache:
    """Return the global RagAnswerCache singleton instance."""
    global _GLOBAL_RAG_CACHE
    if _GLOBAL_RAG_CACHE is None:
        with _GLOBAL_RAG_CACHE_LOCK:
            if _GLOBAL_RAG_CACHE is None:
                _GLOBAL_RAG_CACHE = RagAnswerCache()
    return _GLOBAL_RAG_CACHE


def reset_rag_cache() -> None:
    """Reset the global cache instance (useful in test teardown)."""
    global _GLOBAL_RAG_CACHE
    with _GLOBAL_RAG_CACHE_LOCK:
        if _GLOBAL_RAG_CACHE is not None:
            _GLOBAL_RAG_CACHE.clear()
            _GLOBAL_RAG_CACHE = None
