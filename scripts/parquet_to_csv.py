"""Convert a Parquet file to CSV (used once to prepare the NYC taxi data).

The TLC publishes trip records as Parquet. rowcheck itself has no
dependencies and reads CSV and SQLite, so this helper is the only place that
needs a third-party library:

    python -m pip install pyarrow
    python scripts/parquet_to_csv.py yellow_tripdata_2026-09.parquet yellow_tripdata_2026-09.csv
"""

from __future__ import annotations

import sys


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        import pyarrow.csv as pc
        import pyarrow.parquet as pq
    except ImportError:
        print("this helper needs pyarrow: python -m pip install pyarrow", file=sys.stderr)
        return 2
    table = pq.read_table(sys.argv[1])
    pc.write_csv(table, sys.argv[2])
    print(f"{sys.argv[1]}: {table.num_rows:,} rows, {table.num_columns} columns -> {sys.argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
