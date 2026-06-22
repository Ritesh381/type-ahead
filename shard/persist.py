"""Durable, on-disk snapshot of a shard's MUTABLE state.

What needs to survive a restart:
  * counts    -> store.bumps      (search increments applied on top of base counts)
  * trending  -> recency scores   (decayed recent-search activity)
  * inserted  -> store.inserted   (brand-new queries that weren't in the dataset)

What does NOT (rebuildable / transient by design):
  * the product index  -> reloaded from the shard CSV on startup
  * the suggestion cache -> just a speed-up; repopulates from the index
  * the write buffer    -> transient; see the crash trade-off below

Format: one JSON file per shard at /state/<node>.json:
    {"bumps": {norm: int},
     "recency": {norm: [score, last_ts]},
     "inserted": [[count, title, img, asin, price, stars, reviews, category, norm], ...]}

Writes are ATOMIC (write tmp -> os.replace) so a crash mid-write can never
corrupt the snapshot; the worst case is losing the deltas since the last flush
(<= FLUSH_INTERVAL seconds). For stronger durability you'd add a write-ahead log
or back the store with a real DB.
"""

from __future__ import annotations

import json
import os


def load_state(path: str) -> tuple[dict, dict, list]:
    """Return (bumps, recency_scores, inserted_records). Empty if no/invalid file."""
    if not os.path.exists(path):
        return {}, {}, []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}, {}, []
    bumps = {k: int(v) for k, v in data.get("bumps", {}).items()}
    recency = {k: (float(v[0]), float(v[1]))
               for k, v in data.get("recency", {}).items()}
    inserted = data.get("inserted", [])
    return bumps, recency, inserted


def save_state(path: str, bumps: dict, recency_snapshot: dict,
               inserted: list) -> None:
    """Atomically persist counts + trending + inserted queries. `recency_snapshot`
    is already {norm: [score, last_ts]} (see RecencyTracker.snapshot())."""
    payload = {"bumps": bumps, "recency": recency_snapshot,
               "inserted": [list(r) for r in inserted]}
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)   # atomic on POSIX
