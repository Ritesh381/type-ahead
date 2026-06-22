"""Partition the raw Amazon dataset into one CSV per shard, WITH the product
metadata the frontend needs for product cards.

For every product:
  query    = title
  count    = boughtInLastMonth        (popularity proxy; tune later)
  bucket   = normalize(title)[:3]
  shard    = HashRing.get(bucket)      <-- same ring the gateway uses to route
  + metadata: img, asin, price, stars, reviews, category(name)

Run from the typeahead/ directory:
    python3 loader/partition.py
Stdlib only -> runs with system python3.
"""

import csv
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from shared.consistent_hash import HashRing
from shared.keys import normalize, bucket_of

NODES = ["shard-0", "shard-1", "shard-2"]
RAW = REPO_ROOT / "amazon_products.csv"
CATEGORIES = REPO_ROOT / "amazon_categories.csv"
OUT_DIR = REPO_ROOT / "data"
OUT_COLS = ["query", "count", "img", "asin", "price", "stars", "reviews", "category"]

csv.field_size_limit(10 * 1024 * 1024)


def to_int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def load_categories() -> dict:
    cats = {}
    if CATEGORIES.exists():
        with CATEGORIES.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                cats[row["id"]] = row["category_name"]
    return cats


def main() -> None:
    if not RAW.exists():
        sys.exit(f"Raw dataset not found at {RAW}")
    OUT_DIR.mkdir(exist_ok=True)
    cats = load_categories()
    ring = HashRing(NODES)

    writers, files = {}, {}
    counts = {n: 0 for n in NODES}
    rows_read = 0
    try:
        for i, node in enumerate(NODES):
            fh = (OUT_DIR / f"shard_{i}.csv").open("w", newline="", encoding="utf-8")
            files[node] = fh
            w = csv.writer(fh)
            w.writerow(OUT_COLS)
            writers[node] = w

        with RAW.open(newline="", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                rows_read += 1
                title = (row.get("title") or "").strip()
                norm = normalize(title)
                if len(norm) < 3:
                    continue
                node = ring.get(bucket_of(norm))
                writers[node].writerow([
                    title,
                    to_int(row.get("boughtInLastMonth")),
                    row.get("imgUrl") or "",
                    row.get("asin") or "",
                    row.get("price") or "0",
                    row.get("stars") or "0",
                    to_int(row.get("reviews")),
                    cats.get(row.get("category_id"), "Unknown"),
                ])
                counts[node] += 1
                if rows_read % 200_000 == 0:
                    print(f"  read {rows_read:,} rows...")
    finally:
        for fh in files.values():
            fh.close()

    total = sum(counts.values())
    print(f"\nDone. Read {rows_read:,} rows -> {total:,} products written.")
    for node in NODES:
        pct = 100 * counts[node] / total if total else 0
        print(f"  {node}: {counts[node]:,} products ({pct:.1f}%)")


if __name__ == "__main__":
    main()
