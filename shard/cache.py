"""Per-shard suggestion cache.

This is the node-local half of the DISTRIBUTED cache. The cache is "distributed"
because it is spread across the 3 shard containers, and the gateway's
consistent-hash ring decides which shard (and therefore which cache) owns a given
prefix. So routing + caching share ONE mechanism.

  * key   = full normalized query (e.g. "iphone case"), not just the bucket
  * value = the computed suggestion list
  * TTL   = entries expire so stale rankings never live forever
  * invalidation = the flusher deletes entries for buckets whose counts changed
"""

from __future__ import annotations

import time


class TTLCache:
    def __init__(self, ttl_seconds: float = 60.0):
        self.ttl = ttl_seconds
        self._store: dict[str, tuple[float, list]] = {}  # key -> (expiry, value)
        self.hits = 0
        self.misses = 0

    def get(self, key: str):
        entry = self._store.get(key)
        if entry is None:
            self.misses += 1
            return None
        expiry, value = entry
        if time.time() >= expiry:        # lazy expiry
            self._store.pop(key, None)
            self.misses += 1
            return None
        self.hits += 1
        return value

    def set(self, key: str, value) -> None:
        self._store[key] = (time.time() + self.ttl, value)

    def peek(self, key: str) -> str:
        """Report hit/miss WITHOUT counting it (used by /cache/debug)."""
        entry = self._store.get(key)
        if entry is None:
            return "miss"
        return "hit" if time.time() < entry[0] else "expired"

    def invalidate_buckets(self, buckets: set[str]) -> int:
        """Drop every cached key whose 3-char prefix is in `buckets`."""
        doomed = [k for k in self._store if k[:3] in buckets]
        for k in doomed:
            self._store.pop(k, None)
        return len(doomed)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "entries": len(self._store),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
        }
