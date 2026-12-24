import os
import sqlite3

import pytest

from rowcheck.check import exit_status, run_rules
from rowcheck.errors import ConfigError, InputError
from rowcheck.rules import parse_rules
from rowcheck.store import QueryTimeout, Workspace, make_converter


def _snapshot(path):
    with open(path, "rb") as f:
        return os.path.getsize(path), f.read()


def test_tolerances_and_severity(run):
    results = run(
        """
[[rules]]
name = "strict"
type = "not_null"
column = "v"
[[rules]]
name = "two allowed"
type = "not_null"
column = "v"
max_failures = 2
[[rules]]
name = "rate allowed"
type = "not_null"
column = "v"
max_failure_rate = 0.25
[[rules]]
name = "only a warning"
type = "not_null"
column = "v"
severity = "warn"
""",
        data="k,v\n1,a\n2,\n3,\n4,b\n5,c\n6,d\n7,e\n8,f\n",
    )
    assert results["strict"].status == "fail"
    assert results["two allowed"].status == "pass" and results["two allowed"].allowed == 2
    assert results["rate allowed"].status == "pass"
    assert results["only a warning"].status == "warn"
    assert exit_status([results["only a warning"], results["two allowed"]]) == 0
    assert exit_status(list(results.values())) == 1
    assert results["strict"].failure_rate == 0.25


def test_missing_column_and_table_become_error_results(run):
    results = run(
        """
[[rules]]
name = "no column"
type = "not_null"
column = "ghost"
[[rules]]
name = "no table"
type = "row_count"
table = "ghosts"
min = 1
[[rules]]
name = "bad sql"
type = "sql"
sql = "SELECT * FROM nowhere"
""",
        data="a\n1\n",
    )
    assert results["no column"].status == "error"
    assert "has no column 'ghost'" in results["no column"].message
    assert "no table named 'ghosts'" in results["no table"].message
    assert results["bad sql"].status == "error" and "SQL error" in results["bad sql"].message
    assert exit_status(list(results.values())) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT load_extension('evil')",
        "SELECT * FROM pragma_database_list",
        "WITH x AS (SELECT 1) INSERT INTO data VALUES (1)",
        "SELECT writefile('x', 'y')",
    ],
)
def test_custom_sql_cannot_do_anything_but_read(run, sql):
    rules = f'[[rules]]\nname = "r"\ntype = "sql"\nsql = "{sql}"\n'
    try:
        results = run(rules, data="a\n1\n")
    except ConfigError:
        return  # refused even earlier, when the rule file was read
    assert results["r"].status == "error"


def test_authorizer_blocks_writes_attach_and_pragma(make_csv, tmp_path):
    with Workspace() as ws:
        ws.add("data", make_csv("d.csv", "a\n1\n2\n"))
        for statement in (
            "DELETE FROM data",
            "UPDATE data SET a = 9",
            "DROP TABLE data",
            "CREATE TABLE x (y)",
            f"ATTACH DATABASE '{tmp_path / 'other.db'}' AS other",
            "PRAGMA writable_schema = 1",
        ):
            with pytest.raises(sqlite3.DatabaseError):
                ws.query(statement)
        assert ws.query("SELECT COUNT(*) FROM data")[1] == [(2,)]
    assert not (tmp_path / "other.db").exists()


def test_runaway_query_is_stopped_by_the_time_limit(run):
    results = run(
        """
[[rules]]
name = "forever"
type = "sql"
sql = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT x FROM c WHERE x < 0"
""",
        timeout=0.3,
        data="a\n1\n",
    )
    assert results["forever"].status == "error"
    assert "stopped after 0.3 seconds" in results["forever"].message


def test_query_row_cap_and_timeout_exception(make_csv):
    with Workspace() as ws:
        ws.add("data", make_csv("d.csv", "a\n" + "\n".join(str(i) for i in range(500)) + "\n"))
        _names, rows = ws.query("SELECT a FROM data", max_rows=7)
        assert len(rows) == 7
        with pytest.raises(QueryTimeout):
            ws.query(
                "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) "
                "SELECT COUNT(*) FROM c",
                timeout=0.2,
            )
        # The connection is still usable after a timeout.
        assert ws.query("SELECT COUNT(*) FROM data")[1] == [(500,)]


def test_sqlite_source_is_checked_in_place_and_never_modified(make_db, make_csv):
    db = make_db(
        "shop.db",
        "CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, name TEXT);"
        "INSERT INTO customers VALUES (1,'Ana'),(2,'Bo');"
        "CREATE TABLE unused (x);",
    )
    before = _snapshot(db)
    rule_file = parse_rules(
        {
            "default_table": "orders",
            "rules": [
                {
                    "type": "foreign_key",
                    "column": "customer_id",
                    "ref_table": "customers",
                },
                {"type": "unique", "table": "customers", "column": "customer_id"},
                {
                    "name": "write attempt",
                    "type": "sql",
                    "sql": "SELECT * FROM customers WHERE name = 'x'",
                },
            ],
        }
    )
    with Workspace() as ws:
        ws.add("orders", make_csv("o.csv", "order_id,customer_id\n1,1\n2,3\n"))
        ws.add("customers", db, table="customers")
        results = run_rules(rule_file.rules, ws)
        with pytest.raises(sqlite3.DatabaseError):
            ws.query("DELETE FROM customers")
        with pytest.raises(sqlite3.DatabaseError):
            ws.query("DELETE FROM src1.customers")
    assert [r.status for r in results] == ["fail", "pass", "pass"]
    assert results[0].failing == 1
    assert _snapshot(db) == before


def test_workspace_removes_its_temporary_folder(make_csv):
    ws = Workspace()
    folder = ws._dir
    ws.add("data", make_csv("d.csv", "a\n1\n"))
    ws.query("SELECT 1")
    assert os.path.isdir(folder)
    ws.close()
    assert not os.path.exists(folder)


def test_workspace_errors(make_csv, tmp_path):
    with Workspace() as ws:
        path = make_csv("d.csv", "a\n1\n")
        ws.add("data", path)
        with pytest.raises(ConfigError, match="defined twice"):
            ws.add("data", path)
        with pytest.raises(InputError, match="file not found"):
            ws.add("other", str(tmp_path / "nope.csv"))
        with pytest.raises(ConfigError, match="only applies to SQLite"):
            ws.add("third", path, table="t")


def test_converter_keeps_identifiers_as_text():
    convert = make_converter(frozenset({"", "NA"}))
    assert convert("") is None and convert("NA") is None
    assert convert("12") == 12 and isinstance(convert("12"), int)
    assert convert("-3.50") == -3.5 and convert("1.5e3") == 1500.0
    for text in ("007", "+5", "1e5", "1,000", " 12", "12 ", "0x1F", "nan", "inf", "9" * 25):
        assert convert(text) == text


def test_null_values_option_turns_words_into_null(run):
    results = run(
        """
[options]
null_values = ["", "NA"]
[[rules]]
type = "not_null"
column = "v"
[[rules]]
type = "type"
column = "v"
is = "integer"
""",
        data="k,v\n1,5\n2,NA\n3,\n4,7\n",
    )
    assert results["not_null:v"].failing == 2
    assert results["type:v"].failing == 0
