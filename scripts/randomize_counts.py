"""Set a random count (0-1000) on every row of every shard CSV.

Why: the raw `boughtInLastMonth` values are coarse (lots of 0s and a few round
1000/2000/3000), so many prefixes return ties with arbitrary order. Assigning a
random count in [0, 1000] gives every product a distinct-ish rank, making the
demo's ranking visibly meaningful.

Seeded so the result is reproducible. Run from typeahead/:
    python3 scripts/randomize_counts.py
Then reload the shards:
    docker-compose restart shard0 shard1 shard2
"""

import csv
import random
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA = REPO_ROOT / "data"
SHARDS = ["shard_0.csv", "shard_1.csv", "shard_2.csv"]

csv.field_size_limit(10 * 1024 * 1024)
random.seed(42)  # reproducible


def main() -> None:
    for name in SHARDS:
        path = DATA / name
        if not path.exists():
            sys.exit(f"Missing {path} — run loader/partition.py first.")
        tmp = path.with_suffix(".tmp")
        rows = 0
        with path.open(newline="", encoding="utf-8") as fin, \
                tmp.open("w", newline="", encoding="utf-8") as fout:
            reader = csv.reader(fin)
            writer = csv.writer(fout)
            header = next(reader)
            count_idx = header.index("count")
            writer.writerow(header)
            for row in reader:
                row[count_idx] = random.randint(0, 1000)
                writer.writerow(row)
                rows += 1
        tmp.replace(path)
        print(f"{name}: rewrote count for {rows:,} rows (random 0-1000)")


if __name__ == "__main__":
    main()
