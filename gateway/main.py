"""Gateway / content-based router + frontend host.

The ONLY service the browser talks to. It:
  * routes /suggest and /search to the ONE shard that owns the query's bucket,
    using the same consistent-hash ring the partitioner used;
  * fans out /trending and /stats across all shards and merges;
  * serves the static frontend (search UI + docs page).

It is NOT a round-robin load balancer: it routes by key (bucket = q[:3]).
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from shared.consistent_hash import HashRing
from shared.keys import normalize, bucket_of, BUCKET_LEN

NODES = [n.strip() for n in os.environ.get(
    "SHARD_NODES", "shard-0,shard-1,shard-2").split(",") if n.strip()]

SHARD_URL_MAP = {}
for pair in os.environ.get("SHARD_URL_MAP", "").split(","):
    if "=" in pair:
        name, url = pair.split("=", 1)
        SHARD_URL_MAP[name.strip()] = url.strip()

ring = HashRing(NODES)
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    client = httpx.AsyncClient(timeout=5.0)
    yield
    await client.aclose()


# docs_url disabled so our own /docs page is free to use.
app = FastAPI(title="Typeahead Gateway", lifespan=lifespan,
              docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])


class SearchIn(BaseModel):
    query: str


def route(q: str):
    norm = normalize(q)
    if len(norm) < BUCKET_LEN:
        raise HTTPException(400, f"Type at least {BUCKET_LEN} characters.")
    bucket = bucket_of(norm)
    node = ring.get(bucket)
    url = SHARD_URL_MAP.get(node)
    if not url:
        raise HTTPException(500, f"No URL configured for node {node}")
    return bucket, node, url


# ---------------------------------------------------------------- API --------
@app.get("/suggest")
async def suggest(q: str = Query(...), limit: int = 10, mode: str = "basic"):
    bucket, node, url = route(q)
    resp = await client.get(f"{url}/local/suggest",
                            params={"q": q, "limit": limit, "mode": mode})
    data = resp.json()
    return {
        "q": q, "bucket": bucket, "routed_to": node,
        "cache": data.get("cache"), "mode": mode,
        "suggestions": data.get("suggestions", []),
    }


@app.post("/search")
async def search(body: SearchIn):
    _, node, url = route(body.query)
    resp = await client.post(f"{url}/local/search", json={"query": body.query})
    out = resp.json()
    out["routed_to"] = node
    return out


@app.get("/trending")
async def trending(n: int = 10):
    merged = []
    for node, url in SHARD_URL_MAP.items():
        try:
            r = await client.get(f"{url}/local/trending", params={"n": n})
            merged.extend(r.json().get("trending", []))
        except Exception:  # noqa: BLE001
            continue
    merged.sort(key=lambda x: x["recent_score"], reverse=True)
    return {"trending": merged[:n]}


@app.get("/cache/debug")
async def cache_debug(prefix: str = Query(...)):
    bucket, node, url = route(prefix)
    r = await client.get(f"{url}/local/cache/peek", params={"prefix": prefix})
    return {
        "prefix": prefix, "bucket": bucket, "owning_node": node,
        "node_url": url, "cache_status": r.json().get("status"),
    }


@app.get("/ring/balance")
def ring_balance():
    import string
    alphabet = string.ascii_lowercase + string.digits
    counts = {n: 0 for n in NODES}
    total = 0
    for a in alphabet:
        for b in alphabet:
            for c in alphabet:
                counts[ring.get(a + b + c)] += 1
                total += 1
    return {"total_buckets_sampled": total, "distribution": {
        n: {"buckets": counts[n], "pct": round(100 * counts[n] / total, 2)}
        for n in NODES}}


@app.get("/stats")
async def stats():
    out = {"shards": {}}
    for node, url in SHARD_URL_MAP.items():
        try:
            out["shards"][node] = (await client.get(f"{url}/local/stats")).json()
        except Exception as e:  # noqa: BLE001
            out["shards"][node] = {"error": str(e)}
    return out


@app.get("/health")
async def health():
    out = {}
    for node, url in SHARD_URL_MAP.items():
        try:
            out[node] = (await client.get(f"{url}/health")).json()
        except Exception as e:  # noqa: BLE001
            out[node] = {"error": str(e)}
    return {"gateway": "ok", "shards": out}


# ------------------------------------------------------------- frontend ------
@app.get("/")
def home():
    return FileResponse(FRONTEND / "index.html")


@app.get("/docs")
def docs_page():
    return FileResponse(FRONTEND / "docs.html")


app.mount("/static", StaticFiles(directory=str(FRONTEND)), name="static")
