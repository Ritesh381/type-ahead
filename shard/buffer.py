"""Write buffer for batched count updates.

Goal: never write to the primary store on every /search. Instead we collect
submissions in memory, AGGREGATE repeated queries, and flush in batches.

  * add()        -> on every search; O(1), aggregates duplicates
  * should_flush -> true after FLUSH_MAX items OR FLUSH_INTERVAL seconds
  * drain()      -> hand the aggregated deltas to the store, reset the buffer

Failure trade-off (viva): if the process crashes before a flush, the buffered
counts are LOST. That is acceptable for typeahead popularity (approximate is
fine) and is the price we pay for cutting DB writes. Mitigations: shorter
interval, append-only WAL, or a durable queue (Kafka).
"""

from __future__ import annotations

import time


class WriteBuffer:
    def __init__(self, flush_max: int = 500, flush_interval: float = 5.0):
        self.flush_max = flush_max
        self.flush_interval = flush_interval
        self._deltas: dict[str, int] = {}
        self._last_flush = time.time()
        # metrics for the performance report
        self.searches_received = 0
        self.flush_count = 0
        self.rows_written = 0

    def add(self, norm_query: str, original: str) -> None:
        entry = self._deltas.get(norm_query)
        if entry is None:
            self._deltas[norm_query] = [1, original]   # [count, original text]
        else:
            entry[0] += 1
        self.searches_received += 1

    def should_flush(self) -> bool:
        if not self._deltas:
            return False
        return (len(self._deltas) >= self.flush_max
                or time.time() - self._last_flush >= self.flush_interval)

    def drain(self) -> dict[str, int]:
        deltas = self._deltas
        self._deltas = {}
        self._last_flush = time.time()
        if deltas:
            self.flush_count += 1
            self.rows_written += len(deltas)
        return deltas

    def stats(self) -> dict:
        reduction = (round(self.searches_received / self.rows_written, 2)
                     if self.rows_written else None)
        return {
            "searches_received": self.searches_received,
            "pending": len(self._deltas),
            "flushes": self.flush_count,
            "rows_written_to_store": self.rows_written,
            "write_reduction_x": reduction,  # searches per actual store write
        }
