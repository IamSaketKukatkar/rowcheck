"""Compare two snapshots of the same table.

Part one works from two profiles (so it streams and uses little memory):
schema changes, row counts, null rates and how far each column's distribution
moved. Part two is optional and needs a key: both snapshots are loaded into
SQLite and compared row by row with anti-joins.
"""

from __future__ import annotations

from bisect import bisect_left

from rowcheck.profile import TableProfile
from rowcheck.reader import quote_ident
from rowcheck.sketches import DDSketch
from rowcheck.sqltext import count_of, first_rows, select
from rowcheck.stats import chi2_homogeneity, ks_pvalue, psi
from rowcheck.store import Workspace

PSI_MODERATE = 0.10
PSI_MAJOR = 0.25
NULL_MODERATE = 0.01
NULL_MAJOR = 0.05
# A number column with this few different values is compared value by value
# (like a category); with more, its distribution is compared instead.
CATEGORY_MAX_FOR_NUMBERS = 20
NUMERIC_TYPES = ("integer", "float", "mostly integer", "mostly float")
ORDER = {"stable": 0, "moderate": 1, "major": 2}

THRESHOLD_NOTES = [
    "PSI (population stability index) is one number for how far a column's shape moved: "
    "split the old values into bins, see what share of rows lands in each bin before and "
    "after, and add up (new% - old%) x ln(new% / old%).",
    f"PSI below {PSI_MODERATE:.2f}: stable. {PSI_MODERATE:.2f} to {PSI_MAJOR:.2f}: moderate, "
    f"worth a look. Above {PSI_MAJOR:.2f}: major. These cut-offs are a long-standing rule of "
    "thumb from credit scoring, not a law of nature.",
    "Numbers also get a two-sample Kolmogorov-Smirnov test and categories a chi-square test. "
    "With millions of rows almost any tiny difference is 'statistically significant', so the "
    "p-value is shown for information and the verdict uses the size of the change (PSI).",
    f"A null rate that moves by {NULL_MODERATE:.0%} of rows is moderate and by "
    f"{NULL_MAJOR:.0%} is major. A changed type is always major. A category value that is new "
    "or has vanished is at least moderate.",
]


def _worse(a: str, b: str) -> str:
    return a if ORDER[a] >= ORDER[b] else b


def _psi_verdict(value: float) -> str:
    if value >= PSI_MAJOR:
        return "major"
    return "moderate" if value >= PSI_MODERATE else "stable"


def numeric_drift(old: DDSketch, new: DDSketch) -> dict:
    """PSI over the old snapshot's deciles and a KS test, both from the sketches."""
    edges = sorted({old.key(old.quantile(q / 10)) for q in range(1, 10)})
    bins_old = [0.0] * (len(edges) + 1)
    bins_new = [0.0] * (len(edges) + 1)
    for sketch, bins in ((old, bins_old), (new, bins_new)):
        for key, _value, count in sketch.buckets():
            bins[bisect_left(edges, key)] += count
    # KS: the largest gap between the two cumulative curves, bucket by bucket.
    cum_old = {k: c for k, _v, c in old.buckets()}
    cum_new = {k: c for k, _v, c in new.buckets()}
    run_old = run_new = d = 0.0
    for key in sorted(set(cum_old) | set(cum_new)):
        run_old += cum_old.get(key, 0.0)
        run_new += cum_new.get(key, 0.0)
        d = max(d, abs(run_old / old.count - run_new / new.count))
    return {
        "method": "numeric",
        "psi": psi(bins_old, bins_new),
        "bins": len(bins_old),
        "test": "kolmogorov-smirnov",
        "statistic": d,
        "p_value": ks_pvalue(d, old.count, new.count),
    }


def categorical_drift(old: dict[str, int], new: dict[str, int]) -> dict:
    values = sorted(set(old) | set(new))
    a = [float(old.get(v, 0)) for v in values]
    b = [float(new.get(v, 0)) for v in values]
    stat, dof, p = chi2_homogeneity(a, b)
    return {
        "method": "categorical",
        "psi": psi(a, b),
        "bins": len(values),
        "test": "chi-square",
        "statistic": stat,
        "dof": dof,
        "p_value": p,
        "new_values": sorted((v for v in new if v not in old), key=lambda v: -new[v])[:20],
        "vanished_values": sorted((v for v in old if v not in new), key=lambda v: -old[v])[:20],
        "new_value_count": sum(1 for v in new if v not in old),
        "vanished_value_count": sum(1 for v in old if v not in new),
    }


def diff_profiles(old: TableProfile, new: TableProfile) -> dict:
    old_cols = [c["name"] for c in old.data["columns"]]
    new_cols = [c["name"] for c in new.data["columns"]]
    common = [c for c in old_cols if c in new_cols]
    schema = {
        "added": [c for c in new_cols if c not in old_cols],
        "removed": [c for c in old_cols if c not in new_cols],
        "reordered": [c for c in new_cols if c in old_cols] != common,
        "type_changes": [],
    }
    rows_old, rows_new = old.data["rows"], new.data["rows"]
    columns = []
    for name in common:
        a, b = old.column(name), new.column(name)
        entry: dict = {
            "name": name,
            "type_old": a["type"],
            "type_new": b["type"],
            "null_rate_old": a["null_rate"] + a["blank_rate"],
            "null_rate_new": b["null_rate"] + b["blank_rate"],
            "distinct_old": a["distinct"]["count"],
            "distinct_new": b["distinct"]["count"],
            "verdict": "stable",
            "reasons": [],
        }
        if a["type"] != b["type"] and "empty" not in (a["type"], b["type"]):
            schema["type_changes"].append({"column": name, "old": a["type"], "new": b["type"]})
            entry["verdict"] = "major"
            entry["reasons"].append(f"type changed from {a['type']} to {b['type']}")
        shift = abs(entry["null_rate_new"] - entry["null_rate_old"])
        if shift >= NULL_MODERATE:
            level = "major" if shift >= NULL_MAJOR else "moderate"
            entry["verdict"] = _worse(entry["verdict"], level)
            entry["reasons"].append(
                f"missing values went from {entry['null_rate_old']:.2%} "
                f"to {entry['null_rate_new']:.2%} of rows"
            )
        drift = None
        if a["present"] and b["present"]:
            counted = a.get("value_counts") is not None and b.get("value_counts") is not None
            numeric = a["type"] in NUMERIC_TYPES and b["type"] in NUMERIC_TYPES
            few = max(a["distinct"]["count"], b["distinct"]["count"]) <= CATEGORY_MAX_FOR_NUMBERS
            if counted and (few or not numeric):
                drift = categorical_drift(a["value_counts"], b["value_counts"])
            elif (
                a["type"] in NUMERIC_TYPES
                and b["type"] in NUMERIC_TYPES
                and old.sketches[name].count
                and new.sketches[name].count
            ):
                drift = numeric_drift(old.sketches[name], new.sketches[name])
                entry["mean_old"] = a["numeric"]["mean"]
                entry["mean_new"] = b["numeric"]["mean"]
                entry["median_old"] = a["numeric"]["quantiles"]["p50"]
                entry["median_new"] = b["numeric"]["quantiles"]["p50"]
        if drift is not None:
            entry["drift"] = drift
            level = _psi_verdict(drift["psi"])
            if level != "stable":
                entry["reasons"].append(f"PSI {drift['psi']:.3f} ({level} shift in distribution)")
            entry["verdict"] = _worse(entry["verdict"], level)
            if drift.get("new_value_count") or drift.get("vanished_value_count"):
                entry["verdict"] = _worse(entry["verdict"], "moderate")
                if drift["new_value_count"]:
                    shown = ", ".join(repr(v) for v in drift["new_values"][:5])
                    count = drift["new_value_count"]
                    noun = "value" if count == 1 else "values"
                    entry["reasons"].append(f"{count} new {noun}: {shown}")
                if drift["vanished_value_count"]:
                    shown = ", ".join(repr(v) for v in drift["vanished_values"][:5])
                    count = drift["vanished_value_count"]
                    verb = "value no longer appears" if count == 1 else "values no longer appear"
                    entry["reasons"].append(f"{count} {verb}: {shown}")
        columns.append(entry)
    worst = "stable"
    for entry in columns:
        worst = _worse(worst, entry["verdict"])
    schema_changed = bool(
        schema["added"] or schema["removed"] or schema["type_changes"] or schema["reordered"]
    )
    return {
        "old": {"path": old.data["source"]["path"], "rows": rows_old},
        "new": {"path": new.data["source"]["path"], "rows": rows_new},
        "row_change": rows_new - rows_old,
        "row_change_pct": (rows_new - rows_old) / rows_old * 100 if rows_old else None,
        "schema": schema,
        "schema_changed": schema_changed,
        "columns": columns,
        "worst_verdict": worst,
        "thresholds": {
            "psi_moderate": PSI_MODERATE,
            "psi_major": PSI_MAJOR,
            "null_moderate": NULL_MODERATE,
            "null_major": NULL_MAJOR,
        },
        "key_diff": None,
    }


def key_diff(workspace: Workspace, key: list[str], sample: int = 5, timeout: float = 600.0) -> dict:
    """Row-level comparison of tables ``old`` and ``new`` in ``workspace`` by key."""
    old, new = workspace.tables["old"], workspace.tables["new"]
    shared = [c for c in old.columns if c in new.columns and c not in key]
    k = ", ".join(quote_ident(c) for c in key)
    on = " AND ".join(f"o.{quote_ident(c)} = n.{quote_ident(c)}" for c in key)
    nk = ", ".join(f"n.{quote_ident(c)}" for c in key)
    ok = ", ".join(f"o.{quote_ident(c)}" for c in key)
    for name, info in (("old", old), ("new", new)):
        if info.has_rowid:
            workspace.index(name, key)

    def scalar(sql: str) -> int:
        return workspace.query(sql, timeout=timeout)[1][0][0] or 0

    def rows(sql: str) -> list[list]:
        found = workspace.query(first_rows(sql), [sample], timeout=timeout, max_rows=max(sample, 1))
        return [list(r) for r in found[1]]

    old_t, new_t = '"old" AS o', '"new" AS n'
    joined = f"{old_t}\nJOIN {new_t} ON {on}"
    sql = {
        # Keys that occur more than once: GROUP BY the key, keep groups of 2+.
        "duplicate_keys_old": select("1", '"old"', tail=f"GROUP BY {k}\nHAVING COUNT(*) > 1"),
        "duplicate_keys_new": select("1", '"new"', tail=f"GROUP BY {k}\nHAVING COUNT(*) > 1"),
        # Anti-joins: rows on one side with no partner on the other.
        "added": select(nk, new_t, f"NOT EXISTS ({select('1', old_t, on)})".replace("\n", " ")),
        "removed": select(ok, old_t, f"NOT EXISTS ({select('1', new_t, on)})".replace("\n", " ")),
    }
    out: dict = {
        "key": key,
        "duplicate_keys_old": scalar(count_of(sql["duplicate_keys_old"])),
        "duplicate_keys_new": scalar(count_of(sql["duplicate_keys_new"])),
        "added": scalar(count_of(sql["added"])),
        "removed": scalar(count_of(sql["removed"])),
        "added_sample": rows(sql["added"]),
        "removed_sample": rows(sql["removed"]),
        "changed": 0,
        "changed_by_column": {},
        "changed_sample": [],
        "compared_columns": shared,
    }
    if shared:
        # IS NOT is the NULL-safe "differs": NULL IS NOT 5 is true, NULL IS NOT NULL is false.
        differs = [f"o.{quote_ident(c)} IS NOT n.{quote_ident(c)}" for c in shared]
        any_differs = " OR ".join(differs)
        sql["changed"] = select(nk, joined, any_differs)
        sums = ", ".join(f"SUM({d})" for d in differs)
        per_column = workspace.query(select(f"COUNT(*), {sums}", joined), timeout=timeout)[1][0]
        out["matched"] = per_column[0]
        out["changed_by_column"] = {c: n for c, n in zip(shared, per_column[1:], strict=True) if n}
        out["changed"] = scalar(count_of(sql["changed"]))
        pairs = ", ".join(f"o.{quote_ident(c)}, n.{quote_ident(c)}" for c in shared)
        for row in rows(select(f"{nk}, {pairs}", joined, any_differs)):
            key_values, rest = row[: len(key)], row[len(key) :]
            changes = {
                c: [rest[2 * i], rest[2 * i + 1]]
                for i, c in enumerate(shared)
                if rest[2 * i] != rest[2 * i + 1]
            }
            out["changed_sample"].append({"key": key_values, "changes": changes})
    out["sql"] = sql
    return out
