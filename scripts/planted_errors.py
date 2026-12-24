"""Planted-error test: can the rules find errors we put there on purpose?

Three steps, all seeded so the run can be repeated exactly:

    # 1. Keep only plausible rows of a real month of taxi trips, add a row
    #    number as trip_id, and split them into a reference half and a target half.
    python scripts/planted_errors.py prepare yellow_tripdata_2026-09.csv work/

    # 2. Suggest rules from the *reference* half (the tool never sees the target),
    #    add the hand-written rules, and plant known errors into the target half.
    python scripts/planted_errors.py plant work/ examples/taxi_zone_lookup.csv

    # 3. Run the rules on the planted file and score them against the truth.
    python scripts/planted_errors.py score work/

``trip_id`` is the only made-up column; it exists so that duplicate-key errors
have a key to break. Every other value is real until step 2 changes it.
"""

from __future__ import annotations

import csv
import json
import os
import random
import subprocess  # nosec B404 - runs this project's own CLI with a fixed argument list
import sys
from datetime import datetime

SEED = 20261224
RATE = 0.002  # each kind of error is planted into 0.2% of the target rows
MONTH = ("2026-09-01 00:00:00", "2026-10-01 00:00:00")
DT = "%Y-%m-%d %H:%M:%S.%f"

HAND_WRITTEN_RULES = '''
# ---- hand-written rules (a profile cannot guess these) ----

[tables.zones]
path = "zones.csv"

[[rules]]
name = "hand: trip_id is unique"
type = "unique"
column = "trip_id"

[[rules]]
name = "hand: no repeated rows"
type = "duplicate_rows"

[[rules]]
name = "hand: pickup time format"
type = "regex"
column = "tpep_pickup_datetime"
pattern = "^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}[.][0-9]{6}$"

[[rules]]
name = "hand: pickup zone exists"
type = "foreign_key"
column = "PULocationID"
ref_table = "zones"
ref_column = "LocationID"

[[rules]]
name = "hand: cash trips record no tip"
type = "conditional"
when = { column = "payment_type", op = "=", value = 2 }
then = { column = "tip_amount", op = "=", value = 0 }

[[rules]]
name = "hand: dropoff is not before pickup"
type = "sql"
sql = """
SELECT rowid AS _row, tpep_pickup_datetime, tpep_dropoff_datetime
FROM target
WHERE tpep_dropoff_datetime < tpep_pickup_datetime
"""
'''


def is_plausible(r: dict) -> bool:
    """The filter that defines a 'clean' trip for this experiment."""
    try:
        if any(r[c] == "" for c in r if c != "request_source"):
            return False
        if r["VendorID"] not in ("1", "2") or r["payment_type"] not in ("1", "2"):
            return False
        if r["RatecodeID"] not in ("1", "2", "3", "4", "5") or r["store_and_fwd_flag"] != "N":
            return False
        if not 1 <= int(r["passenger_count"]) <= 6:
            return False
        if not 0 < float(r["trip_distance"]) <= 100:
            return False
        if not 0 < float(r["fare_amount"]) <= 500 or not 0 < float(r["total_amount"]) <= 1000:
            return False
        money = (
            "extra",
            "mta_tax",
            "tip_amount",
            "tolls_amount",
            "improvement_surcharge",
            "congestion_surcharge",
            "Airport_fee",
            "cbd_congestion_fee",
        )
        if any(float(r[c]) < 0 for c in money):
            return False
        if r["payment_type"] == "2" and float(r["tip_amount"]) != 0:
            return False
        if not MONTH[0] <= r["tpep_pickup_datetime"] < MONTH[1]:
            return False
        start = datetime.strptime(r["tpep_pickup_datetime"], DT)
        end = datetime.strptime(r["tpep_dropoff_datetime"], DT)
        if not 60 <= (end - start).total_seconds() <= 6 * 3600:
            return False
        return 1 <= int(r["PULocationID"]) <= 263 and 1 <= int(r["DOLocationID"]) <= 263
    except ValueError:
        return False


def prepare(source: str, work: str) -> None:
    os.makedirs(work, exist_ok=True)
    seen: set[tuple] = set()
    total = kept = 0
    with (
        open(source, encoding="utf-8", newline="") as src,
        open(os.path.join(work, "reference.csv"), "w", encoding="utf-8", newline="") as ref,
        open(os.path.join(work, "target_clean.csv"), "w", encoding="utf-8", newline="") as tgt,
    ):
        reader = csv.DictReader(src)
        fields = ["trip_id"] + [f for f in reader.fieldnames if f != "request_source"]
        writers = [csv.DictWriter(f, fields, extrasaction="ignore") for f in (ref, tgt)]
        for w in writers:
            w.writeheader()
        for row in reader:
            total += 1
            if not is_plausible(row):
                continue
            key = tuple(row[f] for f in fields[1:])
            if key in seen:
                continue
            seen.add(key)
            kept += 1
            row["trip_id"] = str(total)
            writers[kept % 2].writerow(row)
    print(f"{total:,} rows read, {kept:,} kept as clean, split into two halves")


def plant(work: str, zones: str) -> None:
    rng = random.Random(SEED)
    with open(os.path.join(work, "target_clean.csv"), encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = list(reader)
    col = {name: i for i, name in enumerate(header)}
    n = len(rows)
    per_kind = round(n * RATE)
    kinds = [
        "missing",
        "duplicate_key",
        "bad_category",
        "range_gross",
        "range_subtle",
        "bad_format",
        "wrong_type",
        "orphan_key",
        "broken_condition",
        "time_order",
    ]
    cash = [i for i, r in enumerate(rows) if r[col["payment_type"]] == "2"]
    picked: set[int] = set()
    truth: dict[str, list[int]] = {}
    chosen_cash = rng.sample(cash, per_kind)
    picked.update(chosen_cash)
    free = [i for i in range(n) if i not in picked]
    rng.shuffle(free)
    plan = {"broken_condition": chosen_cash}
    cursor = 0
    for kind in kinds:
        if kind not in plan:
            plan[kind] = free[cursor : cursor + per_kind]
            cursor += per_kind
    donors = free[cursor : cursor + per_kind]
    cursor += per_kind
    copies = free[cursor : cursor + per_kind]
    max_seen = max(float(r[col["trip_distance"]]) for r in rows)
    for i in plan["missing"]:
        rows[i][col["passenger_count"]] = ""
    for i, donor in zip(plan["duplicate_key"], donors, strict=True):
        rows[i][col["trip_id"]] = rows[donor][col["trip_id"]]
    for k, i in enumerate(plan["bad_category"]):
        if k % 2:
            rows[i][col["payment_type"]] = "7"
        else:
            rows[i][col["VendorID"]] = "9"
    for k, i in enumerate(plan["range_gross"]):
        if k % 2:
            rows[i][col["trip_distance"]] = f"{float(rows[i][col['trip_distance']]) + 5000:g}"
        else:
            rows[i][col["fare_amount"]] = f"{-float(rows[i][col['fare_amount']]):g}"
    for i in plan["range_subtle"]:
        # A wrong but believable value: three times the real distance, kept inside
        # the largest distance in the file. A range rule cannot see this.
        tripled = min(float(rows[i][col["trip_distance"]]) * 3, max_seen)
        rows[i][col["trip_distance"]] = f"{tripled:.2f}"
    for i in plan["bad_format"]:
        moment = datetime.strptime(rows[i][col["tpep_pickup_datetime"]], DT)
        rows[i][col["tpep_pickup_datetime"]] = moment.strftime("%m/%d/%Y %H:%M")
    for i in plan["wrong_type"]:
        rows[i][col["tolls_amount"]] = rows[i][col["tolls_amount"]] + " USD"
    for i in plan["orphan_key"]:
        rows[i][col["PULocationID"]] = str(rng.randrange(300, 1000))
    for i in plan["broken_condition"]:
        rows[i][col["tip_amount"]] = f"{rng.randrange(1, 20)}.5"
    for i in plan["time_order"]:
        a, b = col["tpep_pickup_datetime"], col["tpep_dropoff_datetime"]
        rows[i][a], rows[i][b] = rows[i][b], rows[i][a]
    for kind, indexes in plan.items():
        truth[kind] = sorted(i + 1 for i in indexes)  # 1-based data row numbers
    truth["duplicate_key_donors"] = sorted(i + 1 for i in donors)
    truth["duplicate_row_ids"] = sorted(rows[i][col["trip_id"]] for i in copies)
    extra = [list(rows[i]) for i in copies]
    rows.extend(extra)
    with open(os.path.join(work, "target_planted.csv"), "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    with open(os.path.join(work, "truth.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": SEED, "rate": RATE, "rows": n, "per_kind": per_kind, "truth": truth}, f)
    with (
        open(zones, encoding="utf-8", newline="") as src,
        open(os.path.join(work, "zones.csv"), "w", encoding="utf-8", newline="") as dst,
    ):
        dst.write(src.read())
    suggested = subprocess.run(  # nosec B603
        [
            sys.executable,
            "-m",
            "rowcheck",
            "suggest",
            os.path.join(work, "reference.csv"),
            "--name",
            "target",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    with open(os.path.join(work, "rules.toml"), "w", encoding="utf-8") as f:
        f.write(suggested + HAND_WRITTEN_RULES)
    print(f"planted {per_kind:,} errors of each of {len(kinds) + 1} kinds into {n:,} rows")


# Which rule type is *meant* to catch each kind of planted error.
EXPECTED = {
    "missing": "not_null",
    "duplicate_key": "unique",
    "duplicate_row": "duplicate_rows",
    "bad_category": "accepted_values",
    "range_gross": "range",
    "range_subtle": "range",
    "bad_format": "regex",
    "wrong_type": "type",
    "orphan_key": "foreign_key",
    "broken_condition": "conditional",
    "time_order": "sql",
}


def run_check(work: str, data: str, out: str) -> dict:
    result = subprocess.run(  # nosec B603
        [
            sys.executable,
            "-m",
            "rowcheck",
            "check",
            os.path.join(work, data),
            "--rules",
            os.path.join(work, "rules.toml"),
            "--json",
            "--sample",
            "0",
            "--failed-rows",
            os.path.join(work, out),
            "--max-failed-rows",
            "100000000",
            "--timeout",
            "1800",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(result.stderr)
    return json.loads(result.stdout)


def flagged_rows(payload: dict) -> dict[str, dict[str, set[int]]]:
    """rule type -> rule name -> set of failing data row numbers."""
    by_type: dict[str, dict[str, set[int]]] = {}
    files = {os.path.basename(p)[:2]: p for p in payload["failed_rows_files"]}
    for index, r in enumerate(payload["results"], start=1):
        rows: set[int] = set()
        path = files.get(f"{index:02d}")
        if path and r["type"] not in ("row_count", "freshness"):
            with open(path, encoding="utf-8", newline="") as f:
                reader = csv.reader(f)
                next(reader)
                rows = {int(line[0]) for line in reader}
        by_type.setdefault(r["type"], {})[r["name"]] = rows
    return by_type


def score(work: str) -> None:
    with open(os.path.join(work, "truth.json"), encoding="utf-8") as f:
        meta = json.load(f)
    truth = {k: set(v) for k, v in meta["truth"].items() if k != "duplicate_row_ids"}
    with open(os.path.join(work, "target_planted.csv"), encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)
        trip_ids = [row[0] for row in reader]
    copied_ids = set(meta["truth"]["duplicate_row_ids"])
    # A copied row shows up twice; both the original and the copy count as planted.
    truth["duplicate_row"] = {i + 1 for i, t in enumerate(trip_ids) if t in copied_ids}
    truth["duplicate_key"] |= truth.pop("duplicate_key_donors")
    any_planted = set().union(*truth.values())

    baseline = flagged_rows(run_check(work, "target_clean.csv", "failed_clean"))
    planted = flagged_rows(run_check(work, "target_planted.csv", "failed_planted"))

    print(
        f"target rows: {meta['rows']:,} (+{len(copied_ids):,} appended copies), "
        f"seed {meta['seed']}, {meta['per_kind']:,} errors per kind\n"
    )
    print("| planted error | rule type meant to catch it | planted rows | found | recall |")
    print("|---|---|---:|---:|---:|")
    summary = {"recall": {}, "precision": {}}
    for kind, rule_type in EXPECTED.items():
        hits = (
            set().union(*planted.get(rule_type, {}).values()) if planted.get(rule_type) else set()
        )
        want = truth[kind]
        if kind == "duplicate_row":
            # The rule reports the extra copy only; which of the two rows SQLite
            # numbers as the copy is arbitrary, so count trip_ids, not rows.
            found_ids = {trip_ids[r - 1] for r in hits}
            found, total = len(found_ids & copied_ids), len(copied_ids)
        else:
            found, total = len(hits & want), len(want)
        summary["recall"][kind] = found / total
        print(f"| {kind} | {rule_type} | {total:,} | {found:,} | {found / total:.1%} |")
    print(
        "\n| rule type | rules | rows flagged | carry a planted error | precision | "
        "flagged on the untouched target |"
    )
    print("|---|---:|---:|---:|---:|---:|")
    for rule_type, rules in sorted(planted.items()):
        if rule_type in ("row_count", "freshness"):
            continue
        hits = set().union(*rules.values())
        good = len(hits & any_planted)
        base = baseline.get(rule_type, {})
        base_hits = len(set().union(*base.values())) if base else 0
        precision = good / len(hits) if hits else None
        summary["precision"][rule_type] = precision
        shown = "n/a" if precision is None else f"{precision:.1%}"
        print(
            f"| {rule_type} | {len(rules)} | {len(hits):,} | {good:,} | {shown} | {base_hits:,} |"
        )
    with open(os.path.join(work, "score.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def main() -> int:
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "prepare":
        prepare(args[1], args[2])
    elif len(args) == 3 and args[0] == "plant":
        plant(args[1], args[2])
    elif len(args) == 2 and args[0] == "score":
        score(args[1])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
