"""Run compiled rules and collect the results."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime

from rowcheck.errors import ConfigError
from rowcheck.reader import quote_ident
from rowcheck.rules import Rule, compile_rule
from rowcheck.store import QueryTimeout, Workspace


@dataclass
class RuleResult:
    name: str
    type: str
    table: str
    severity: str
    status: str  # pass | fail | warn | error
    failing: int = 0
    total: int = 0
    allowed: int = 0
    sql: str = ""
    params: list = field(default_factory=list)
    message: str = ""
    description: str = ""
    sample_columns: list[str] = field(default_factory=list)
    sample_rows: list[list] = field(default_factory=list)
    focus: list[str] = field(default_factory=list)  # the columns the rule is about
    elapsed_ms: float = 0.0

    @property
    def failure_rate(self) -> float:
        return self.failing / self.total if self.total else 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["failure_rate"] = self.failure_rate
        return d


def run_rules(
    rules: list[Rule],
    workspace: Workspace,
    sample: int = 5,
    timeout: float = 60.0,
    now: datetime | None = None,
) -> list[RuleResult]:
    totals: dict[str, int] = {}
    results = []
    for rule in rules:
        results.append(_run_one(rule, workspace, totals, sample, timeout, now))
    return results


def _table_total(workspace: Workspace, table: str, totals: dict[str, int], timeout: float) -> int:
    if table not in totals:
        _names, rows = workspace.query(
            f"SELECT COUNT(*) FROM {quote_ident(table)}",  # nosec B608
            timeout=timeout,
        )
        totals[table] = rows[0][0]
    return totals[table]


def _run_one(
    rule: Rule,
    workspace: Workspace,
    totals: dict[str, int],
    sample: int,
    timeout: float,
    now: datetime | None,
) -> RuleResult:
    result = RuleResult(
        name=rule.name,
        type=rule.type,
        table=rule.table,
        severity=rule.severity,
        status="error",
        description=rule.description,
        focus=_focus(rule),
    )
    started = time.perf_counter()
    try:
        compiled = compile_rule(rule, workspace.tables, now)
        result.sql, result.params = compiled.sql, compiled.params
        result.total = _table_total(workspace, rule.table, totals, timeout)
        # The rule's query is wrapped, never edited: COUNT(*) over it gives the
        # number of failing rows, LIMIT over it gives a few examples.
        _names, rows = workspace.query(
            f"SELECT COUNT(*) FROM (\n{compiled.sql}\n)",  # nosec B608
            compiled.params,
            timeout=timeout,
        )
        result.failing = rows[0][0]
        if result.failing and sample > 0:
            names, rows = workspace.query(
                f"SELECT * FROM (\n{compiled.sql}\n) LIMIT ?",  # nosec B608
                [*compiled.params, sample],
                timeout=timeout,
                max_rows=sample,
            )
            result.sample_columns = names
            result.sample_rows = [list(r) for r in rows]
        if compiled.row_level and rule.type != "sql":
            result.allowed = max(rule.max_failures, int(rule.max_failure_rate * result.total))
        else:
            result.allowed = rule.max_failures
        if result.failing <= result.allowed:
            result.status = "pass"
        else:
            result.status = "fail" if rule.severity == "error" else "warn"
        result.message = _describe(rule, result)
    except ConfigError as exc:
        result.message = str(exc)
    except QueryTimeout as exc:
        result.message = f"query {exc}"
    except sqlite3.Error as exc:
        result.message = f"SQL error: {exc}"
    result.elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    return result


def _focus(rule: Rule) -> list[str]:
    p = rule.params
    columns = [p["column"]] if "column" in p else list(p.get("columns", []))
    for side in ("when", "then"):
        columns += [x["column"] for x in p.get(side, [])]
    return list(dict.fromkeys(columns))


def _describe(rule: Rule, r: RuleResult) -> str:
    if rule.type in ("row_count", "freshness"):
        if not r.failing:
            return "ok"
        row = dict(zip(r.sample_columns, r.sample_rows[0], strict=True)) if r.sample_rows else {}
        if rule.type == "row_count":
            return f"table has {row.get('row_count', r.total):,} rows, outside the allowed bounds"
        return f"newest value is {row.get('latest')!r}, checked at {row.get('checked_at')}"
    if not r.failing:
        return f"0 of {r.total:,} rows fail"
    text = f"{r.failing:,} failing rows"
    if rule.type != "sql" and r.total:
        text = f"{r.failing:,} of {r.total:,} rows fail ({r.failure_rate:.4%})"
    if r.status == "pass":
        text += f", within the allowed {r.allowed:,}"
    return text


def export_failures(
    rule: Rule, workspace: Workspace, limit: int, timeout: float, now: datetime | None = None
) -> tuple[list[str], list[tuple]]:
    """All failing rows of one rule, up to ``limit``."""
    compiled = compile_rule(rule, workspace.tables, now)
    return workspace.query(
        f"SELECT * FROM (\n{compiled.sql}\n) LIMIT ?",  # nosec B608
        [*compiled.params, limit],
        timeout=timeout,
        max_rows=limit,
    )


def exit_status(results: list[RuleResult]) -> int:
    return 1 if any(r.status in ("fail", "error") for r in results) else 0
