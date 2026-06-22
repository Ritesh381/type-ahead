"""Per-shard product index + writable count overlay.

Memory design (defend in viva):
  * The 1.4M products are stored as TUPLES, grouped into buckets (first 3
    normalized chars) and sorted by EFFECTIVE count DESC. Tuples are far lighter
    than dicts/objects, so all three shards fit comfortably in RAM.
  * Count increments from /search are NOT rewritten into every tuple; they live
    in a small `bumps` dict (norm -> extra_count). Only searched queries appear
    there, so it stays tiny.
        effective_count = base_count + bumps.get(norm, 0)
  * Brand-new queries (no matching product) are INSERTED as lightweight records
    so they become suggestable, and are tracked in `inserted` for persistence.
  * Both updates are applied only by BATCH FLUSHES from the write buffer, which
    also re-sort the touched buckets -> this is why suggestions are *eventually*
    consistent, and why ordering reflects updated counts after a flush.

Record tuple layout (index by position):
    0 count(base)  1 title  2 img  3 asin  4 price  5 stars  6 reviews  7 category  8 norm
"""

from __future__ import annotations

from shared.keys import normalize, bucket_of

C, TITLE, IMG, ASIN, PRICE, STARS, REVIEWS, CAT, NORM = range(9)


class ProductStore:
    def __init__(self):
        self.buckets: dict[str, list[tuple]] = {}
        self.bumps: dict[str, int] = {}        # writable count overlay
        self.inserted: dict[str, tuple] = {}   # user-searched queries not in the dataset
        self.size = 0

    # ---- loading -----------------------------------------------------------
    def add(self, rec: tuple) -> None:
        norm = rec[NORM]
        if len(norm) < 3:
            return
        self.buckets.setdefault(bucket_of(norm), []).append(rec)
        self.size += 1

    def finalize(self) -> None:
        """Sort every bucket by EFFECTIVE count (so restored bumps/inserts order
        correctly at startup, not just by base count)."""
        for entries in self.buckets.values():
            entries.sort(key=self._eff, reverse=True)

    @staticmethod
    def new_record(query: str, count: int) -> tuple:
        """A lightweight record for a query that wasn't in the dataset."""
        norm = normalize(query)
        return (count, query, "", "", "0", "0", 0, "User search", norm)

    # ---- writes (applied in batches by the flusher) ------------------------
    def apply_writes(self, deltas: dict[str, tuple]) -> set[str]:
        """Apply a batch of writes. `deltas` maps norm -> (count, original_text).

        For an existing query: add to its `bumps` overlay.
        For a new query: INSERT a lightweight record so it becomes suggestable.
        Each touched bucket is re-sorted by effective count so basic-mode ranking
        reflects the new counts. Returns the set of touched buckets.
        """
        by_bucket: dict[str, list] = {}
        for norm, (count, original) in deltas.items():
            by_bucket.setdefault(norm[:3], []).append((norm, count, original))

        touched = set()
        for bucket, items in by_bucket.items():
            blist = self.buckets.setdefault(bucket, [])
            existing = {rec[NORM] for rec in blist}
            for norm, count, original in items:
                if norm in existing:                       # known query -> bump
                    self.bumps[norm] = self.bumps.get(norm, 0) + count
                else:                                      # new query -> insert
                    rec = self.new_record(original, count)
                    blist.append(rec)
                    existing.add(norm)
                    self.inserted[norm] = rec
                    self.size += 1
            blist.sort(key=self._eff, reverse=True)        # keep ranking correct
            touched.add(bucket)
        return touched

    def restore_inserted(self, records: list) -> None:
        """Re-add persisted user-inserted queries on startup (before finalize)."""
        for r in records:
            rec = tuple(r)
            self.inserted[rec[NORM]] = rec
            self.buckets.setdefault(bucket_of(rec[NORM]), []).append(rec)
            self.size += 1

    def _eff(self, rec: tuple) -> int:
        return rec[C] + self.bumps.get(rec[NORM], 0)

    @staticmethod
    def _to_dict(rec: tuple, count: int) -> dict:
        return {
            "title": rec[TITLE],
            "count": count,
            "img": rec[IMG],
            "url": f"https://www.amazon.com/dp/{rec[ASIN]}" if rec[ASIN] else "",
            "price": rec[PRICE],
            "stars": rec[STARS],
            "reviews": rec[REVIEWS],
            "category": rec[CAT],
        }

    # ---- reads -------------------------------------------------------------
    def suggest(self, q: str, limit: int = 10, recency=None) -> list[dict]:
        """Return up to `limit` products whose title starts with `q`.

        Basic ranking  = effective_count (buckets are kept sorted by it).
        Enhanced (when `recency` is given) = effective_count blended with a
        time-decayed recent-search score, so currently-hot items rise.
        """
        q_norm = normalize(q)
        if len(q_norm) < 3:
            return []
        candidates = self.buckets.get(q_norm[:3], ())

        scan = 0
        scored = []
        for rec in candidates:
            if not rec[NORM].startswith(q_norm):
                continue
            eff = self._eff(rec)
            if recency is None:                # bucket already sorted by eff -> stop early
                scored.append((eff, rec))
                if len(scored) >= limit:
                    break
            else:                              # recency can reorder -> scan a window
                score = eff + recency.boost(rec[NORM])
                scored.append((score, rec))
                scan += 1
                if scan >= 200:
                    break

        scored.sort(key=lambda x: x[0], reverse=True)
        return [self._to_dict(rec, self._eff(rec)) for _, rec in scored[:limit]]

    def has_bucket(self, prefix: str) -> bool:
        return bucket_of(prefix) in self.buckets
