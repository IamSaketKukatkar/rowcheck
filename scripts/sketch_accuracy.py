"""Measure the sketches against exact answers on real files.

For every column that the profiler had to sketch (more than 10,000 different
values), this script makes a second pass that keeps *everything* in memory
(a Python set and a sorted array), computes the exact distinct count and the
exact quantiles, and prints how far the sketches were off.

    python scripts/sketch_accuracy.py data/yellow_tripdata_2026-09.csv [more.csv ...]

It needs a lot of memory on purpose: that is the cost the sketches avoid.
"""

from __future__ import annotations

import json
import math
import sys
from array import array

from rowcheck.profile import DEFAULT_NULL_WORDS, QUANTILES, profile_path
from rowcheck.reader import open_reader
from rowcheck.sketches import HyperLogLog

CURVE_SIZES = (100, 1_000, 10_000, 50_000, 100_000, 500_000, 1_000_000, 2_000_000)


def exact_pass(path: str, distinct_cols: list[str], numeric_cols: list[str]):
    with open_reader(path) as reader:
        index = {name: i for i, name in enumerate(reader.columns)}
        sets = {c: set() for c in distinct_cols}
        numbers = {c: array("d") for c in numeric_cols}
        for chunk in reader.chunks():
            for row in chunk:
                for c, seen in sets.items():
                    value = row[index[c]]
                    if value and value.strip() and value.strip() not in DEFAULT_NULL_WORDS:
                        seen.add(value)
                for c, values in numbers.items():
                    text = row[index[c]].strip()
                    try:
                        x = float(text)
                    except ValueError:
                        continue
                    if math.isfinite(x):
                        values.append(x)
    return sets, numbers


def measure(path: str) -> dict:
    profile = profile_path(path).data
    sketched = [c for c in profile["columns"] if not c["distinct"]["exact"]]
    numeric = [c for c in sketched if c.get("numeric", {}).get("quantile_method") == "ddsketch"]
    sets, numbers = exact_pass(path, [c["name"] for c in sketched], [c["name"] for c in numeric])
    out = {"file": path, "rows": profile["rows"], "distinct": [], "quantiles": [], "curve": []}
    for c in sketched:
        truth = len(sets[c["name"]])
        estimate = c["distinct"]["count"]
        out["distinct"].append(
            {
                "column": c["name"],
                "exact": truth,
                "hyperloglog": estimate,
                "relative_error": (estimate - truth) / truth,
            }
        )
    for c in numeric:
        values = sorted(numbers[c["name"]])
        for q in QUANTILES:
            truth = values[math.floor(q * (len(values) - 1))]
            estimate = c["numeric"]["quantiles"][f"p{round(q * 100):02d}"]
            error = abs(estimate - truth) / abs(truth) if truth else abs(estimate - truth)
            out["quantiles"].append(
                {
                    "column": c["name"],
                    "quantile": q,
                    "exact": truth,
                    "ddsketch": estimate,
                    "relative_error": error,
                }
            )
    if sets:
        biggest = max(sets.values(), key=len)
        ordered = sorted(biggest)
        for size in (*CURVE_SIZES, len(ordered)):
            if size > len(ordered):
                continue
            hll = HyperLogLog()
            for value in ordered[:size]:
                hll.add(value)
            out["curve"].append(
                {
                    "distinct": size,
                    "hyperloglog": hll.count(),
                    "relative_error": hll.count() / size - 1,
                }
            )
    return out


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    results = [measure(path) for path in sys.argv[1:]]
    for r in results:
        print(f"\n## {r['file']} ({r['rows']:,} rows)\n")
        print("| column | exact distinct | HyperLogLog | error |")
        print("|---|---:|---:|---:|")
        for d in r["distinct"]:
            print(
                f"| {d['column']} | {d['exact']:,} | {d['hyperloglog']:,} | "
                f"{d['relative_error']:+.2%} |"
            )
        if r["quantiles"]:
            print("\n| column | quantile | exact | DDSketch | relative error |")
            print("|---|---:|---:|---:|---:|")
            for q in r["quantiles"]:
                print(
                    f"| {q['column']} | p{round(q['quantile'] * 100):02d} | {q['exact']:g} | "
                    f"{q['ddsketch']:g} | {q['relative_error']:.3%} |"
                )
        if r["curve"]:
            print("\n| distinct values fed | HyperLogLog | error |")
            print("|---:|---:|---:|")
            for c in r["curve"]:
                print(f"| {c['distinct']:,} | {c['hyperloglog']:,} | {c['relative_error']:+.2%} |")
    errors = [abs(d["relative_error"]) for r in results for d in r["distinct"]]
    q_errors = [q["relative_error"] for r in results for q in r["quantiles"]]
    summary = {
        "hyperloglog_columns": len(errors),
        "hyperloglog_max_abs_error": max(errors, default=None),
        "hyperloglog_mean_abs_error": sum(errors) / len(errors) if errors else None,
        "ddsketch_quantiles": len(q_errors),
        "ddsketch_max_error": max(q_errors, default=None),
    }
    print("\n" + json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
