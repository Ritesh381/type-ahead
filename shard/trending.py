"""Recency-aware trending (the +20% enhancement).

How recent searches are tracked:
    Per searched query we keep a single decayed score + the time it was last
    touched. Only queries that were actually searched live here, so the map is
    small (it does NOT contain all 1.4M products).

How recency affects ranking:
    score(now) = stored_score * 0.5 ** ((now - last) / HALF_LIFE)
    On each search we first decay the old score, then add 1.
    In enhanced /suggest, this decayed score (x RECENCY_WEIGHT) is ADDED to the
    product's effective count, so a currently-hot item can outrank an all-time
    favorite.

How we avoid permanently over-ranking a short-lived spike:
    EXPONENTIAL DECAY. A burst that stops being searched loses half its score
    every HALF_LIFE seconds, so it naturally falls back down. Nothing is pinned
    to the top forever.

Trade-offs (freshness vs latency vs complexity):
    Lazy decay = O(1) per update, no background sweep. Trending is read by
    scanning the small recent-map, which is cheap.
"""

from __future__ import annotations

import time


class RecencyTracker:
    def __init__(self, half_life: float = 300.0, weight: float = 2000.0):
        self.half_life = half_life
        self.weight = weight
        self._scores: dict[str, tuple[float, float]] = {}  # norm -> (score, last_ts)

    def _decayed(self, score: float, last_ts: float, now: float) -> float:
        return score * (0.5 ** ((now - last_ts) / self.half_life))

    def record(self, norm_query: str) -> None:
        now = time.time()
        score, last = self._scores.get(norm_query, (0.0, now))
        self._scores[norm_query] = (self._decayed(score, last, now) + 1.0, now)

    def boost(self, norm_query: str) -> float:
        """Weighted, decayed recency score to add to a suggestion's rank."""
        entry = self._scores.get(norm_query)
        if entry is None:
            return 0.0
        return self.weight * self._decayed(entry[0], entry[1], time.time())

    def snapshot(self) -> dict:
        """Serializable copy for persistence: {norm: [score, last_ts]}."""
        return {q: [s, t] for q, (s, t) in self._scores.items()}

    def restore(self, data: dict) -> None:
        """Load a persisted snapshot back into memory (used on startup)."""
        for q, v in data.items():
            self._scores[q] = (float(v[0]), float(v[1]))

    def top(self, n: int = 10) -> list[dict]:
        now = time.time()
        ranked = sorted(
            ((self._decayed(s, t, now), q) for q, (s, t) in self._scores.items()),
            reverse=True,
        )
        return [{"query": q, "recent_score": round(score, 3)}
                for score, q in ranked[:n] if score > 0.001]
