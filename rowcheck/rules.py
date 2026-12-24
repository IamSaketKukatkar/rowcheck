"""Read a rule file (TOML) and compile every rule to one SQL query.

The idea is the same as a dbt test: **a rule is a SELECT that returns the rows
that break it.** Zero rows back means the rule passed. That makes every check
easy to explain, easy to copy into a SQL console, and easy to count.

Two safety rules hold for all generated SQL:

* table and column names are always quoted with :func:`quote_ident`;
* every value from the rule file travels as a bound parameter (``?``), never
  inside the SQL text.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime

from rowcheck.errors import ConfigError
from rowcheck.reader import quote_ident
from rowcheck.store import INT_RE, REAL_RE, TableInfo

RULE_TYPES = (
    "not_null",
    "unique",
    "accepted_values",
    "range",
    "regex",
    "type",
    "row_count",
    "freshness",
    "foreign_key",
    "conditional",
    "duplicate_rows",
    "sql",
)
COMMON_KEYS = {
    "name",
    "type",
    "table",
    "severity",
    "max_failures",
    "max_failure_rate",
    "description",
}
TYPE_KEYS = {
    "not_null": {"column"},
    "unique": {"column", "columns"},
    "accepted_values": {"column", "values"},
    "range": {"column", "min", "max"},
    "regex": {"column", "pattern"},
    "type": {"column", "is"},
    "row_count": {"min", "max"},
    "freshness": {"column", "max_age"},
    "foreign_key": {"column", "columns", "ref_table", "ref_column", "ref_columns"},
    "conditional": {"when", "then"},
    "duplicate_rows": {"columns"},
    "sql": {"sql"},
}
VALUE_TYPES = ("integer", "number", "text", "date", "datetime", "boolean")
OPERATORS = {
    "=": "=",
    "!=": "<>",
    ">": ">",
    ">=": ">=",
    "<": "<",
    "<=": "<=",
    "in": "IN",
    "not in": "NOT IN",
    "is null": "IS NULL",
    "is not null": "IS NOT NULL",
    "matches": "REGEXP",
}
_AGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([dhm])")
_AGE_UNITS = {"d": 1.0, "h": 1 / 24, "m": 1 / 1440}
SQL_DATE_GLOB = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"


@dataclass
class TableSpec:
    name: str
    path: str
    table: str | None = None
    encoding: str | None = None
    delimiter: str | None = None


@dataclass
class Rule:
    index: int
    name: str
    type: str
    table: str
    severity: str = "error"
    max_failures: int = 0
    max_failure_rate: float = 0.0
    description: str = ""
    params: dict = field(default_factory=dict)


@dataclass
class RuleFile:
    path: str
    default_table: str
    tables: dict[str, TableSpec]
    null_values: frozenset[str]
    rules: list[Rule]


@dataclass
class Compiled:
    """A rule turned into SQL. ``sql`` returns the rows that break the rule."""

    sql: str
    params: list
    row_level: bool = True  # False: the query returns one summary row, not table rows


def _fail(where: str, message: str) -> ConfigError:
    return ConfigError(f"{where}: {message}")


def coerce_value(value: object) -> object:
    """Give a rule value the same shape the CSV loader gives a cell.

    The loader stores ``"42"`` as the integer 42, so a rule that lists the
    accepted value ``"42"`` must be compared as 42 too.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        if INT_RE.fullmatch(value):
            return int(value)
        if REAL_RE.fullmatch(value):
            return float(value)
        return value
    if isinstance(value, int | float):
        return value
    return str(value)  # TOML dates and times compare as their ISO text


def parse_age(value: object, where: str) -> float:
    """``"36h"``, ``"7d"``, ``"90m"`` or a number of days -> days as a float."""
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return float(value)
    if isinstance(value, str):
        m = _AGE_RE.fullmatch(value.strip().lower())
        if m and float(m.group(1)) > 0:
            return float(m.group(1)) * _AGE_UNITS[m.group(2)]
    raise _fail(where, "max_age must be a positive number of days or text like '36h', '7d'")


def load_rule_file(path: str) -> RuleFile:
    if os.path.isdir(path):
        raise ConfigError(f"{path}: is a folder, not a rule file")
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError(f"{path}: rule file not found") from None
    except PermissionError:
        raise ConfigError(f"{path}: permission denied") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: not valid TOML ({exc})") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: rule files must be UTF-8 text") from None
    return parse_rules(raw, path)


def parse_rules(raw: dict, path: str = "<rules>") -> RuleFile:
    unknown = set(raw) - {"default_table", "options", "tables", "rules"}
    if unknown:
        raise _fail(path, f"unknown top-level key {sorted(unknown)[0]!r}")
    default_table = raw.get("default_table", "data")
    if not isinstance(default_table, str) or not default_table:
        raise _fail(path, "default_table must be a non-empty string")
    options = raw.get("options", {})
    if not isinstance(options, dict) or set(options) - {"null_values"}:
        raise _fail(path, "[options] only understands null_values")
    null_values = options.get("null_values", [""])
    if not isinstance(null_values, list) or not all(isinstance(v, str) for v in null_values):
        raise _fail(path, "options.null_values must be a list of strings")
    base = os.path.dirname(os.path.abspath(path))
    tables: dict[str, TableSpec] = {}
    raw_tables = raw.get("tables", {})
    if not isinstance(raw_tables, dict):
        raise _fail(path, "[tables] must be a table of name -> { path = ... }")
    for name, spec in raw_tables.items():
        where = f"{path}: table {name!r}"
        if not isinstance(spec, dict) or not isinstance(spec.get("path"), str):
            raise _fail(where, 'needs path = "file.csv"')
        extra = set(spec) - {"path", "table", "encoding", "delimiter"}
        if extra:
            raise _fail(where, f"unknown key {sorted(extra)[0]!r}")
        for key in ("table", "encoding", "delimiter"):
            if key in spec and not isinstance(spec[key], str):
                raise _fail(where, f"{key} must be a string")
        quote_ident(name)
        tables[name] = TableSpec(
            name=name,
            path=os.path.normpath(os.path.join(base, spec["path"])),
            table=spec.get("table"),
            encoding=spec.get("encoding"),
            delimiter=spec.get("delimiter"),
        )
    raw_rules = raw.get("rules", [])
    if not isinstance(raw_rules, list) or not all(isinstance(r, dict) for r in raw_rules):
        raise _fail(path, "rules must be written as [[rules]] blocks")
    if not raw_rules:
        raise _fail(path, "the file has no [[rules]] blocks")
    rules = [_parse_rule(r, i, default_table, path) for i, r in enumerate(raw_rules, start=1)]
    auto = [not r.get("name") for r in raw_rules]
    counts: dict[str, int] = {}
    for rule in rules:
        counts[rule.name] = counts.get(rule.name, 0) + 1
    for rule, generated in zip(rules, auto, strict=True):
        if generated and counts[rule.name] > 1:
            rule.name = f"{rule.name}#{rule.index}"
    names = [r.name for r in rules]
    for name in names:
        if names.count(name) > 1:
            raise _fail(path, f"two rules are both named {name!r}")
    return RuleFile(path, default_table, tables, frozenset(null_values), rules)


def _parse_rule(raw: dict, index: int, default_table: str, path: str) -> Rule:
    where = f"{path}: rule {index}"
    rule_type = raw.get("type")
    if rule_type not in RULE_TYPES:
        raise _fail(where, f"type must be one of {', '.join(RULE_TYPES)} (got {rule_type!r})")
    name = raw.get("name") or _default_name(raw, rule_type)
    if not isinstance(name, str):
        raise _fail(where, "name must be a string")
    where = f"{path}: rule {index} ({name})"
    unknown = set(raw) - COMMON_KEYS - TYPE_KEYS[rule_type]
    if unknown:
        raise _fail(where, f"unknown key {sorted(unknown)[0]!r} for a {rule_type} rule")
    severity = raw.get("severity", "error")
    if severity not in ("error", "warn"):
        raise _fail(where, "severity must be 'error' or 'warn'")
    max_failures = raw.get("max_failures", 0)
    if not isinstance(max_failures, int) or isinstance(max_failures, bool) or max_failures < 0:
        raise _fail(where, "max_failures must be a whole number, 0 or more")
    rate = raw.get("max_failure_rate", 0.0)
    if not isinstance(rate, int | float) or isinstance(rate, bool) or not 0 <= rate < 1:
        raise _fail(where, "max_failure_rate must be a number from 0 up to (not including) 1")
    table = raw.get("table", default_table)
    if not isinstance(table, str) or not table:
        raise _fail(where, "table must be a non-empty string")
    params = {k: raw[k] for k in TYPE_KEYS[rule_type] if k in raw}
    _validate_params(rule_type, params, where)
    return Rule(
        index=index,
        name=name,
        type=rule_type,
        table=table,
        severity=severity,
        max_failures=max_failures,
        max_failure_rate=float(rate),
        description=str(raw.get("description", "")),
        params=params,
    )


def _default_name(raw: dict, rule_type: str) -> str:
    target = raw.get("column") or raw.get("columns") or ""
    if isinstance(target, list):
        target = "+".join(str(c) for c in target)
    table = raw.get("table")
    prefix = f"{table}." if isinstance(table, str) else ""
    return f"{rule_type}:{prefix}{target}" if target else f"{rule_type}:{prefix}".rstrip(":.")


def _column_list(params: dict, single: str, plural: str, where: str, required: bool) -> list[str]:
    if single in params and plural in params:
        raise _fail(where, f"give either {single} or {plural}, not both")
    if single in params:
        value = [params[single]]
    elif plural in params:
        value = params[plural]
    elif required:
        raise _fail(where, f'needs {single} = "..." (or {plural} = [...])')
    else:
        return []
    if not isinstance(value, list) or not value or not all(isinstance(c, str) and c for c in value):
        raise _fail(where, f"{plural} must be a non-empty list of column names")
    if len(set(value)) != len(value):
        raise _fail(where, f"{plural} lists the same column twice")
    return value


def _need_column(params: dict, where: str) -> None:
    if not isinstance(params.get("column"), str) or not params["column"]:
        raise _fail(where, 'needs column = "..."')


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_regex(pattern: object, where: str) -> None:
    if not isinstance(pattern, str) or not pattern:
        raise _fail(where, "pattern must be a non-empty string")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise _fail(where, f"pattern is not a valid regular expression ({exc})") from None


def _validate_params(rule_type: str, p: dict, where: str) -> None:
    if rule_type in ("not_null", "accepted_values", "range", "regex", "type", "freshness"):
        _need_column(p, where)
    if rule_type == "unique":
        p["columns"] = _column_list(p, "column", "columns", where, True)
        p.pop("column", None)
    elif rule_type == "duplicate_rows":
        if "columns" in p:
            p["columns"] = _column_list(p, "column", "columns", where, True)
    elif rule_type == "accepted_values":
        values = p.get("values")
        if not isinstance(values, list) or not values:
            raise _fail(where, "values must be a non-empty list")
        if any(isinstance(v, list | dict) for v in values):
            raise _fail(where, "values must be plain strings or numbers")
        if len(values) > 5000:
            raise _fail(where, "values has more than 5,000 entries; use a foreign_key rule")
    elif rule_type == "range":
        lo, hi = p.get("min"), p.get("max")
        if lo is None and hi is None:
            raise _fail(where, "needs min, max or both")
        for label, v in (("min", lo), ("max", hi)):
            if v is not None and not (_is_number(v) or isinstance(v, str)):
                v = p[label] = str(v)
        present = [v for v in (p.get("min"), p.get("max")) if v is not None]
        if len({_is_number(v) for v in present}) > 1:
            raise _fail(where, "min and max must both be numbers or both be text")
        if len(present) == 2 and present[0] > present[1]:
            raise _fail(where, "min is greater than max")
    elif rule_type == "regex":
        _check_regex(p.get("pattern"), where)
    elif rule_type == "type":
        if p.get("is") not in VALUE_TYPES:
            raise _fail(where, f"is must be one of {', '.join(VALUE_TYPES)}")
    elif rule_type == "row_count":
        lo, hi = p.get("min"), p.get("max")
        if lo is None and hi is None:
            raise _fail(where, "needs min, max or both")
        for v in (lo, hi):
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
                raise _fail(where, "min and max must be whole numbers, 0 or more")
        if lo is not None and hi is not None and lo > hi:
            raise _fail(where, "min is greater than max")
    elif rule_type == "freshness":
        p["max_age_days"] = parse_age(p.get("max_age"), where)
    elif rule_type == "foreign_key":
        p["columns"] = _column_list(p, "column", "columns", where, True)
        p.pop("column", None)
        if not isinstance(p.get("ref_table"), str) or not p["ref_table"]:
            raise _fail(where, 'needs ref_table = "..."')
        ref = _column_list(p, "ref_column", "ref_columns", where, False) or list(p["columns"])
        p.pop("ref_column", None)
        p["ref_columns"] = ref
        if len(ref) != len(p["columns"]):
            raise _fail(where, "columns and ref_columns must have the same length")
    elif rule_type == "conditional":
        for side in ("when", "then"):
            p[side] = _parse_predicates(p.get(side), f"{where}: {side}")
    elif rule_type == "sql":
        sql = p.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise _fail(where, 'needs sql = "SELECT ..."')
        text = sql.strip().rstrip(";").strip()
        if not re.match(r"(?is)^(select|with)\b", text):
            raise _fail(where, "sql must be a single SELECT (or WITH ... SELECT) statement")
        if ";" in _strip_sql_literals(text):
            raise _fail(where, "sql must be a single statement (found ';')")
        p["sql"] = text


def _strip_sql_literals(sql: str) -> str:
    """Remove quoted strings, quoted names and comments, to look for a stray ``;``."""
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    sql = re.sub(r'"(?:[^"]|"")*"', '""', sql)
    sql = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"/\*.*?\*/", "", sql, flags=re.S)


def _parse_predicates(raw: object, where: str) -> list[dict]:
    items = raw if isinstance(raw, list) else [raw]
    if not items or not all(isinstance(i, dict) for i in items):
        raise _fail(where, "must be { column = ..., op = ..., value = ... } or a list of those")
    out = []
    for item in items:
        extra = set(item) - {"column", "op", "value"}
        if extra:
            raise _fail(where, f"unknown key {sorted(extra)[0]!r}")
        column, op = item.get("column"), item.get("op", "=")
        if not isinstance(column, str) or not column:
            raise _fail(where, 'needs column = "..."')
        if op not in OPERATORS:
            raise _fail(where, f"op must be one of: {', '.join(OPERATORS)}")
        value = item.get("value")
        if op in ("is null", "is not null"):
            if "value" in item:
                raise _fail(where, f"'{op}' takes no value")
        elif op in ("in", "not in"):
            if not isinstance(value, list) or not value:
                raise _fail(where, f"'{op}' needs value = [ ... ]")
            if any(isinstance(v, list | dict) for v in value):
                raise _fail(where, "value must be a list of plain strings or numbers")
        elif op == "matches":
            _check_regex(value, where)
        elif value is None or isinstance(value, list | dict):
            raise _fail(where, f"'{op}' needs a single value")
        out.append({"column": column, "op": op, "value": value})
    return out


# -- compiling to SQL ----------------------------------------------------


def _columns_exist(table: TableInfo, columns: list[str]) -> None:
    for column in columns:
        if column not in table.columns:
            shown = ", ".join(table.columns[:12]) + (" ..." if len(table.columns) > 12 else "")
            raise ConfigError(f"table {table.name!r} has no column {column!r} (columns: {shown})")


def _predicate_sql(pred: dict, params: list) -> str:
    col = quote_ident(pred["column"])
    op = pred["op"]
    if op in ("is null", "is not null"):
        return f"{col} {OPERATORS[op]}"
    if op in ("in", "not in"):
        marks = ", ".join("?" * len(pred["value"]))
        params.extend(coerce_value(v) for v in pred["value"])
        return f"{col} {OPERATORS[op]} ({marks})"
    if op == "matches":
        params.append(pred["value"])
        return f"{col} REGEXP ?"
    params.append(coerce_value(pred["value"]))
    return f"{col} {OPERATORS[op]} ?"


def compile_rule(rule: Rule, tables: dict[str, TableInfo], now: datetime | None = None) -> Compiled:
    """Build the failing-rows query for one rule."""
    if rule.table not in tables:
        raise ConfigError(f"no table named {rule.table!r} (known: {', '.join(sorted(tables))})")
    table = tables[rule.table]
    t = quote_ident(table.name)
    star = 'rowid AS "_row", *' if table.has_rowid else "*"
    p = rule.params
    params: list = []

    if rule.type == "not_null":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        sql = f"SELECT {star}\nFROM {t}\nWHERE {c} IS NULL OR TRIM({c}) = ''"

    elif rule.type == "unique":
        _columns_exist(table, p["columns"])
        cols = ", ".join(quote_ident(c) for c in p["columns"])
        some_key = " OR ".join(f"{quote_ident(c)} IS NOT NULL" for c in p["columns"])
        sql = (
            "SELECT *\nFROM (\n"
            f'  SELECT {star}, COUNT(*) OVER (PARTITION BY {cols}) AS "_copies"\n'
            f"  FROM {t}\n  WHERE {some_key}\n)\n"
            'WHERE "_copies" > 1'
        )

    elif rule.type == "duplicate_rows":
        columns = p.get("columns") or table.columns
        _columns_exist(table, columns)
        cols = ", ".join(quote_ident(c) for c in columns)
        sql = (
            "SELECT *\nFROM (\n"
            f'  SELECT {star}, ROW_NUMBER() OVER (PARTITION BY {cols}) AS "_copy"\n'
            f"  FROM {t}\n)\n"
            'WHERE "_copy" > 1'
        )

    elif rule.type == "accepted_values":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        marks = ", ".join("?" * len(p["values"]))
        params.extend(coerce_value(v) for v in p["values"])
        sql = f"SELECT {star}\nFROM {t}\nWHERE {c} IS NOT NULL AND {c} NOT IN ({marks})"

    elif rule.type == "range":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        numeric = any(_is_number(p.get(k)) for k in ("min", "max"))
        tests = [f"typeof({c}) NOT IN ('integer', 'real')" if numeric else f"typeof({c}) <> 'text'"]
        if p.get("min") is not None:
            tests.append(f"{c} < ?")
            params.append(p["min"])
        if p.get("max") is not None:
            tests.append(f"{c} > ?")
            params.append(p["max"])
        sql = f"SELECT {star}\nFROM {t}\nWHERE {c} IS NOT NULL\n  AND ({' OR '.join(tests)})"

    elif rule.type == "regex":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        params.append(p["pattern"])
        sql = f"SELECT {star}\nFROM {t}\nWHERE {c} IS NOT NULL AND NOT ({c} REGEXP ?)"

    elif rule.type == "type":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        test = {
            "integer": f"typeof({c}) <> 'integer'",
            "number": f"typeof({c}) NOT IN ('integer', 'real')",
            "text": f"typeof({c}) <> 'text'",
            # date('2026-02-30') is '2026-03-02' in SQLite, so comparing the
            # result with the input also catches days that do not exist.
            "date": f"typeof({c}) <> 'text' OR {c} NOT GLOB '{SQL_DATE_GLOB}' "
            f"OR date({c}) IS NOT {c}",
            "datetime": f"typeof({c}) <> 'text' OR {c} NOT GLOB '{SQL_DATE_GLOB}[ T]*' "
            f"OR datetime({c}) IS NULL OR date({c}) IS NOT substr({c}, 1, 10)",
            "boolean": f"lower({c}) NOT IN ('true', 'false', 'yes', 'no', 't', 'f', 'y', 'n', "
            "'0', '1')",
        }[p["is"]]
        sql = f"SELECT {star}\nFROM {t}\nWHERE {c} IS NOT NULL\n  AND ({test})"

    elif rule.type == "row_count":
        tests = []
        if p.get("min") is not None:
            tests.append("COUNT(*) < ?")
            params.append(p["min"])
        if p.get("max") is not None:
            tests.append("COUNT(*) > ?")
            params.append(p["max"])
        sql = f'SELECT COUNT(*) AS "row_count"\nFROM {t}\nHAVING {" OR ".join(tests)}'
        return Compiled(sql, params, row_level=False)

    elif rule.type == "freshness":
        _columns_exist(table, [p["column"]])
        c = quote_ident(p["column"])
        moment = (now or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M:%S")
        params.extend([moment, moment, p["max_age_days"]])
        sql = (
            f'SELECT MAX({c}) AS "latest", ? AS "checked_at"\nFROM {t}\n'
            f"HAVING julianday(MAX({c})) IS NULL\n"
            f"    OR julianday(?) - julianday(MAX({c})) > ?"
        )
        return Compiled(sql, params, row_level=False)

    elif rule.type == "foreign_key":
        if p["ref_table"] not in tables:
            raise ConfigError(
                f"no table named {p['ref_table']!r} (known: {', '.join(sorted(tables))})"
            )
        parent = tables[p["ref_table"]]
        _columns_exist(table, p["columns"])
        _columns_exist(parent, p["ref_columns"])
        pairs = list(zip(p["columns"], p["ref_columns"], strict=True))
        join = " AND ".join(f"c.{quote_ident(a)} = p.{quote_ident(b)}" for a, b in pairs)
        has_key = " AND ".join(f"c.{quote_ident(a)} IS NOT NULL" for a, _ in pairs)
        child_star = 'c.rowid AS "_row", c.*' if table.has_rowid else "c.*"
        sql = (
            f"SELECT {child_star}\nFROM {t} AS c\n"
            f"LEFT JOIN {quote_ident(parent.name)} AS p\n  ON {join}\n"
            f"WHERE {has_key}\n  AND p.{quote_ident(pairs[0][1])} IS NULL"
        )

    elif rule.type == "conditional":
        _columns_exist(table, [x["column"] for x in p["when"] + p["then"]])
        when = " AND ".join(_predicate_sql(x, params) for x in p["when"])
        then = " AND ".join(_predicate_sql(x, params) for x in p["then"])
        sql = f"SELECT {star}\nFROM {t}\nWHERE ({when})\n  AND ({then}) IS NOT TRUE"

    else:  # sql
        return Compiled(p["sql"], [], row_level=True)

    return Compiled(sql, params)
