"""Shard service.

Each shard owns a slice of the dataset (the buckets the ring assigned to it) and
runs the full read+write path for those buckets:
    in-RAM product store  +  TTL suggestion cache  +  write buffer  +
    recency tracker  +  a background batch-flusher.

It knows nothing about the ring or its siblings -- routing is the gateway's job.
"""

import asyncio
import csv
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query
from pydantic import BaseModel

from shared.keys import normalize, bucket_of
from shard.index import ProductStore
from shard.cache import TTLCache
from shard.buffer import WriteBuffer
from shard.trending import RecencyTracker
from shard.persist import load_state, save_state

NODE_NAME = os.environ.get("NODE_NAME", "shard-?")
SHARD_FILE = os.environ.get("SHARD_FILE", "data/shard_0.csv")
STATE_FILE = os.environ.get("STATE_FILE", f"/state/{NODE_NAME}.json")

store = ProductStore()
cache = TTLCache(ttl_seconds=float(os.environ.get("CACHE_TTL", "60")))
buffer = WriteBuffer(
    flush_max=int(os.environ.get("FLUSH_MAX", "500")),
    flush_interval=float(os.environ.get("FLUSH_INTERVAL", "5")),
)
recency = RecencyTracker()


def load_data() -> None:
    csv.field_size_limit(10 * 1024 * 1024)
    with open(SHARD_FILE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                title = row["query"]
                rec = (
                    int(row["count"]), title, row["img"], row["asin"],
                    row["price"], row["stars"], int(row["reviews"]),
                    row["category"], normalize(title),
                )
            except (KeyError, ValueError):
                continue
            store.add(rec)

    # Restore persisted mutable state BEFORE finalize, so buckets get sorted by
    # effective count (base + bumps) and inserted queries are included.
    bumps, recency_state, inserted = load_state(STATE_FILE)
    store.bumps.update(bumps)
    store.restore_inserted(inserted)
    recency.restore(recency_state)
    store.finalize()
    print(f"[{NODE_NAME}] loaded {store.size:,} products / "
          f"{len(store.buckets):,} buckets from {SHARD_FILE}; "
          f"restored {len(bumps):,} counts, {len(inserted):,} inserted, "
          f"{len(recency_state):,} trending from {STATE_FILE}")


def flush_once() -> None:
    """Move aggregated deltas from the buffer into the store, then invalidate the
    cache for any bucket whose ranking may have changed."""
    if not buffer._deltas:
        return
    deltas = buffer.drain()
    touched = store.apply_writes(deltas)
    cache.invalidate_buckets(touched)
    # Persist counts + trending + inserts so they survive a restart (atomic write).
    save_state(STATE_FILE, store.bumps, recency.snapshot(),
               list(store.inserted.values()))


async def flush_loop() -> None:
    while True:
        await asyncio.sleep(1.0)
        if buffer.should_flush():
            flush_once()


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_data()
    task = asyncio.create_task(flush_loop())
    yield
    task.cancel()
    # Flush any buffered deltas and persist a final snapshot on graceful stop.
    flush_once()
    save_state(STATE_FILE, store.bumps, recency.snapshot(),
               list(store.inserted.values()))


app = FastAPI(title=f"Typeahead Shard {NODE_NAME}", lifespan=lifespan)


class SearchIn(BaseModel):
    query: str


@app.get("/health")
def health():
    return {"node": NODE_NAME, "products": store.size, "buckets": len(store.buckets)}


@app.get("/local/suggest")
def local_suggest(q: str = Query(...), limit: int = 10, mode: str = "basic"):
    key = normalize(q)
    cached = cache.get(key)
    if cached is not None:
        return {"node": NODE_NAME, "cache": "hit", "suggestions": cached}
    rec = recency if mode == "trending" else None
    suggestions = store.suggest(q, limit, recency=rec)
    # Only cache the deterministic basic ranking; trending changes with time.
    if mode != "trending":
        cache.set(key, suggestions)
    return {"node": NODE_NAME, "cache": "miss", "suggestions": suggestions}


@app.post("/local/search")
def local_search(body: SearchIn):
    norm = normalize(body.query)
    if norm:
        buffer.add(norm, body.query.strip())   # batched write (keeps original text)
        recency.record(norm)                    # immediate recency signal for trending
    return {"message": "Searched"}


@app.get("/local/trending")
def local_trending(n: int = 10):
    return {"node": NODE_NAME, "trending": recency.top(n)}


@app.get("/local/cache/peek")
def cache_peek(prefix: str = Query(...)):
    return {"node": NODE_NAME, "status": cache.peek(normalize(prefix))}


@app.get("/local/stats")
def local_stats():
    return {"node": NODE_NAME, "cache": cache.stats(), "buffer": buffer.stats()}
