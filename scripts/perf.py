"""Performance report generator.

Measures, against the running gateway (http://localhost:8000):
  1. /suggest latency  (p50 / p95 / p99) under light concurrency
  2. cache hit rate     (delta over the run, read from /stats)
  3. batch-write reduction (searches received vs rows actually written to store)

Stdlib only:  python3 scripts/perf.py
"""

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://localhost:8000"

# A spread of real prefixes (varying length) -> repeats exercise the cache.
PREFIXES = [
    "iph", "ipho", "iphone", "lap", "lapt", "laptop", "cof", "coff", "coffee",
    "head", "headp", "sho", "shoe", "sock", "blu", "blue", "sam", "sams",
    "nik", "nike", "wat", "watch", "boo", "book", "gam", "game", "kit",
    "toy", "cab", "cable", "char", "charg", "case", "pho", "phone", "des",
]
N_REQUESTS = 3000
CONCURRENCY = 12


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read())


def stats_totals():
    s = get("/stats")["shards"]
    hits = misses = recv = written = 0
    for node in s.values():
        c, b = node.get("cache", {}), node.get("buffer", {})
        hits += c.get("hits", 0); misses += c.get("misses", 0)
        recv += b.get("searches_received", 0); written += b.get("rows_written_to_store", 0)
    return hits, misses, recv, written


def percentile(sorted_ms, p):
    if not sorted_ms:
        return 0.0
    idx = min(len(sorted_ms) - 1, int(p / 100 * len(sorted_ms)))
    return sorted_ms[idx]


def one_suggest(i):
    pfx = PREFIXES[i % len(PREFIXES)]
    t0 = time.perf_counter()
    urllib.request.urlopen(f"{BASE}/suggest?q={pfx}&limit=10", timeout=10).read()
    return (time.perf_counter() - t0) * 1000.0  # ms


def main():
    print(f"Warming up + measuring {N_REQUESTS} /suggest calls "
          f"({CONCURRENCY} concurrent)...")
    h0, m0, _, _ = stats_totals()

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
        lat = list(ex.map(one_suggest, range(N_REQUESTS)))

    h1, m1, _, _ = stats_totals()
    lat.sort()
    hits, misses = h1 - h0, m1 - m0
    total = hits + misses
    hit_rate = hits / total if total else 0

    # ---- batch-write demo ----
    print("Firing 1000 /search submissions to demo batch writes...")
    r0_recv, r0_wr = stats_totals()[2:]
    payload = json.dumps({"query": "perf test query alpha"}).encode()

    def post(_):
        req = urllib.request.Request(f"{BASE}/search", data=payload,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
        list(ex.map(post, range(1000)))
    time.sleep(7)  # let the periodic flusher run
    r1_recv, r1_wr = stats_totals()[2:]
    recv, written = r1_recv - r0_recv, r1_wr - r0_wr
    reduction = recv / written if written else float("inf")

    report = {
        "latency_ms": {
            "requests": N_REQUESTS, "concurrency": CONCURRENCY,
            "p50": round(percentile(lat, 50), 2),
            "p95": round(percentile(lat, 95), 2),
            "p99": round(percentile(lat, 99), 2),
            "min": round(lat[0], 2), "max": round(lat[-1], 2),
        },
        "cache": {"hits": hits, "misses": misses, "hit_rate": round(hit_rate, 4)},
        "batch_writes": {
            "searches_received": recv, "rows_written_to_store": written,
            "write_reduction_x": round(reduction, 1),
        },
        "ring_balance": get("/ring/balance")["distribution"],
    }
    print("\n=== PERFORMANCE REPORT ===")
    print(json.dumps(report, indent=2))
    with open("PERFORMANCE.json", "w") as f:
        json.dump(report, f, indent=2)
    print("\nSaved -> PERFORMANCE.json")


if __name__ == "__main__":
    main()
