# Distributed Search Typeahead

A search-typeahead system on the **Amazon Products dataset** (~1.43M products,
248 categories). As you type, it returns the top-10 matching products ranked by
popularity — served from a **distributed cache** across **3 shard containers**
chosen by **consistent hashing**, with **batched + persisted writes** and
**recency-aware trending**.

> **Assignment:** [SST-2028] HLD101 — see [assignment.md](assignment.md).

## Quick start

```bash
cd typeahead

# 0. Put amazon_products.csv + amazon_categories.csv in this folder (see REPORT.md §2).

# 1. Partition the dataset into data/shard_{0,1,2}.csv  (stdlib only, ~10s)
python3 loader/partition.py

# 2. (optional, for a livelier demo) give every row a random count 0–1000
python3 scripts/randomize_counts.py

# 3. Build + run the cluster (3 shards + gateway). Docker Desktop must be running.
docker-compose up --build -d

# 4. Open it
curl -s http://localhost:8000/health     # each shard reports product/bucket counts
open http://localhost:8000                # search UI
open http://localhost:8000/docs           # architecture & docs page
```

Stop: `docker-compose down`. Logs: `docker-compose logs -f gateway`.

## Documentation

| Doc | What it covers |
|---|---|
| [REPORT.md](REPORT.md) | **The submission report** — architecture, dataset+loading, API docs, design choices/trade-offs, performance report. |
| [HOW_IT_WORKS.md](HOW_IT_WORKS.md) | Step-by-step request→response trace + 10 viva questions with answers. |
| [GETTING_STARTED.md](GETTING_STARTED.md) | From-scratch build walkthrough (the learning guide). |
| `/docs` (live) | The same architecture doc rendered in the UI, at `http://localhost:8000/docs`. |
| [assignment.md](assignment.md) | The original problem statement. |

## Requirement coverage

| Assignment requirement | Where |
|---|---|
| Prefix suggestions, ≤10, sorted by count, mixed-case / empty / no-match handled | `shard/index.py`, `gateway/main.py` (`GET /suggest`) |
| UI: search box, dropdown, Enter/button submit, dummy-response display, trending, loading/error, keyboard nav | `frontend/` |
| Dummy `POST /search` → `{"message":"Searched"}` + count update (insert-if-missing) | `shard/main.py`, `shard/index.py` |
| Distributed cache + **consistent hashing** + `GET /cache/debug` (hit/miss) | `shard/cache.py`, `shared/consistent_hash.py`, `gateway/main.py` |
| Trending — basic (count) **and** recency-aware (`mode=trending`) | `shard/trending.py` |
| Batch writes (buffer, aggregate, periodic/size flush) | `shard/buffer.py` |
| Persistence of counts + trending + inserts | `shard/persist.py` |
| Performance report (p95 latency, cache hit rate, write reduction) | [REPORT.md](REPORT.md) §5, `scripts/perf.py` |
| ≥100k-query dataset with counts | Amazon Products (~1.43M) |

## Project structure

```
typeahead/
├── shared/        consistent_hash.py · keys.py        (ring + keying; shared by all)
├── loader/        partition.py                        (split dataset → per-shard CSV)
├── shard/         main.py · index.py · cache.py · buffer.py · trending.py · persist.py
├── gateway/       main.py                             (router + fan-out + UI host)
├── frontend/      index.html · app.js · styles.css · docs.html
├── scripts/       perf.py · randomize_counts.py
├── data/          shard_{0,1,2}.csv   (generated; git-ignored)
├── state/         shard-{0,1,2}.json  (persisted runtime state; git-ignored)
├── docker-compose.yml · Dockerfile · requirements.txt
└── REPORT.md · HOW_IT_WORKS.md · GETTING_STARTED.md · assignment.md
```

## Performance (headline; full report in REPORT.md §5)

- `/suggest` latency: **p50 12 ms · p95 25 ms · p99 36 ms** (3000 calls, 12 concurrent)
- Cache hit rate: **98.8%**
- Batch write reduction: **500×** (1000 searches → 2 store writes)
- Shard balance: 29.6 / 34.6 / 35.8 % over 46,656 buckets

## Demo / screenshots

For submission, capture: the search dropdown with product cards, a submitted search
showing "Searched", the trending chips, and the `/docs` page. Add them under a
`screenshots/` folder and link here. *(Run `python3 scripts/perf.py` to regenerate
`PERFORMANCE.json`.)*
