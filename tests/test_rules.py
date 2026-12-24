import tomllib
from datetime import datetime

import pytest

from rowcheck.errors import ConfigError
from rowcheck.rules import coerce_value, compile_rule, load_rule_file, parse_age, parse_rules
from rowcheck.store import TableInfo

ORDERS = (
    "order_id,customer_id,status,amount,shipped_at,email\n"
    "1,10,shipped,25.5,2026-12-01,a@example.com\n"
    "2,11,pending,10,,b@example.com\n"
    "3,10,shipped,-4,,not-an-email\n"  # negative amount, shipped without a date
    "3,12,lost,abc,2026-02-30,c@example.com\n"  # repeated id, bad status, bad amount/date
    ",99,pending,7,2026-12-03,\n"  # missing id, unknown customer
    "6,11,pending,10,2026-12-04,d@example.com\n"
    "6,11,pending,10,2026-12-04,d@example.com\n"  # exact duplicate row
)
CUSTOMERS = "customer_id,name\n10,Ana\n11,Bo\n12,Cy\n"


def parse(text):
    return parse_rules(tomllib.loads(text))


def test_every_rule_type_finds_the_planted_rows(run):
    results = run(
        """
default_table = "orders"
[[rules]]
type = "not_null"
column = "order_id"
[[rules]]
type = "unique"
column = "order_id"
[[rules]]
name = "composite"
type = "unique"
columns = ["order_id", "customer_id"]
[[rules]]
type = "accepted_values"
column = "status"
values = ["shipped", "pending"]
[[rules]]
type = "range"
column = "amount"
min = 0
max = 1000
[[rules]]
type = "regex"
column = "email"
pattern = "^[^@]+@[^@]+$"
[[rules]]
type = "type"
column = "shipped_at"
is = "date"
[[rules]]
type = "row_count"
min = 1
max = 5
[[rules]]
type = "foreign_key"
column = "customer_id"
ref_table = "customers"
[[rules]]
type = "conditional"
when = { column = "status", op = "=", value = "shipped" }
then = { column = "shipped_at", op = "is not null" }
[[rules]]
type = "duplicate_rows"
[[rules]]
name = "amount is text"
type = "sql"
sql = "SELECT order_id FROM orders WHERE typeof(amount) = 'text'"
""",
        orders=ORDERS,
        customers=CUSTOMERS,
    )
    failing = {name: r.failing for name, r in results.items()}
    assert failing == {
        "not_null:order_id": 1,
        "unique:order_id": 4,  # both rows with id 3 and both with id 6
        "composite": 2,  # only the exact duplicate pair shares (6, 11)
        "accepted_values:status": 1,
        "range:amount": 2,  # -4 and 'abc'
        "regex:email": 1,
        "type:shipped_at": 1,  # 2026-02-30 does not exist
        "row_count": 1,
        "foreign_key:customer_id": 1,
        "conditional": 1,
        "duplicate_rows": 1,
        "amount is text": 1,
    }
    assert all(r.status == "fail" for r in results.values())
    assert results["not_null:order_id"].sample_rows[0][0] == 5  # _row = 5th data row
    assert "PARTITION BY" in results["unique:order_id"].sql
    assert "LEFT JOIN" in results["foreign_key:customer_id"].sql


def test_clean_table_passes_everything(run):
    results = run(
        """
[[rules]]
type = "not_null"
column = "id"
[[rules]]
type = "unique"
column = "id"
[[rules]]
type = "type"
column = "id"
is = "integer"
[[rules]]
type = "type"
column = "at"
is = "datetime"
[[rules]]
type = "duplicate_rows"
[[rules]]
type = "row_count"
min = 2
""",
        data="id,at\n1,2026-01-01 10:00:00\n2,2026-01-01T11:30:00\n",
    )
    assert {r.status for r in results.values()} == {"pass"}


def test_values_are_bound_parameters_not_sql_text(run):
    evil = "x'); DROP TABLE data; --"
    results = run(
        f"""
[[rules]]
type = "accepted_values"
column = "v"
values = ["ok", "{evil}"]
[[rules]]
name = "still there"
type = "row_count"
min = 3
""",
        data=f'v\nok\n"{evil}"\nbad\n',
    )
    first = results["accepted_values:v"]
    assert first.failing == 1 and evil not in first.sql and evil in first.params
    assert results["still there"].status == "pass"


def test_hostile_column_and_table_names_are_quoted(run):
    name = 'we"ird; DROP TABLE data; --'
    toml_name = name.replace('"', '\\"')
    results = run(
        f"""
[[rules]]
name = "nn"
type = "not_null"
column = "{toml_name}"
[[rules]]
name = "uq"
type = "unique"
column = "{toml_name}"
[[rules]]
name = "count"
type = "row_count"
min = 3
""",
        data=f'"{name.replace(chr(34), chr(34) * 2)}",b\n1,x\n,y\n1,z\n',
    )
    assert results["nn"].failing == 1
    assert results["uq"].failing == 2
    assert '"we""ird; DROP TABLE data; --"' in results["nn"].sql
    assert results["count"].status == "pass"


def test_numbers_and_text_load_with_their_own_types(run):
    results = run(
        """
[[rules]]
name = "zip stays text"
type = "sql"
sql = "SELECT * FROM data WHERE typeof(zip) <> 'text'"
[[rules]]
name = "qty is integer"
type = "type"
column = "qty"
is = "integer"
[[rules]]
name = "accepted as text or number"
type = "accepted_values"
column = "qty"
values = ["1", 2]
""",
        data="zip,qty\n00501,1\n10001,2\n02134,x\n",
    )
    assert results["zip stays text"].failing == 0  # 10001 too, because 00501 is padded
    assert results["qty is integer"].failing == 1
    assert results["accepted as text or number"].failing == 1


def test_freshness_uses_the_given_clock():
    table = {"data": TableInfo("data", ["at"], "x.csv", True)}
    rule = parse('[[rules]]\ntype = "freshness"\ncolumn = "at"\nmax_age = "36h"\n').rules[0]
    compiled = compile_rule(rule, table, datetime(2026, 12, 24, 12, 0, 0))
    assert compiled.params == ["2026-12-24 12:00:00", "2026-12-24 12:00:00", 1.5]
    assert not compiled.row_level and "julianday" in compiled.sql


def test_freshness_pass_fail_and_unreadable_dates(run):
    from rowcheck.check import run_rules
    from rowcheck.store import Workspace

    rule_file = parse(
        '[[rules]]\ntype = "freshness"\ncolumn = "at"\nmax_age = "2d"\n'
        '[[rules]]\nname = "bad"\ntype = "freshness"\ncolumn = "us"\nmax_age = 2\n'
    )
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "f.csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("at,us\n2026-12-20 08:00:00,12/20/2026\n2026-12-22 09:00:00,12/22/2026\n")
        with Workspace() as ws:
            ws.add("data", path)
            fresh = run_rules(rule_file.rules, ws, now=datetime(2026, 12, 23, 9, 0, 0))
            stale = run_rules(rule_file.rules, ws, now=datetime(2026, 12, 30, 9, 0, 0))
    assert fresh[0].status == "pass"
    assert stale[0].status == "fail" and "2026-12-22 09:00:00" in stale[0].message
    # A date SQLite cannot read must fail loudly, not pass silently.
    assert fresh[1].status == "fail"


def test_conditional_with_several_predicates_and_null_then(run):
    results = run(
        """
[[rules]]
type = "conditional"
when = [
  { column = "kind", op = "in", value = ["card", "upi"] },
  { column = "amount", op = ">", value = 0 },
]
then = [
  { column = "ref", op = "matches", value = "^R[0-9]+$" },
]
""",
        data="kind,amount,ref\ncard,5,R1\nupi,9,\ncash,5,\ncard,0,\ncard,2,zzz\n",
    )
    assert results["conditional"].failing == 2  # the upi row with no ref, and 'zzz'


def test_range_on_text_dates(run):
    results = run(
        '[[rules]]\ntype = "range"\ncolumn = "d"\nmin = "2026-01-01"\nmax = "2026-12-31"\n',
        data="d\n2026-06-01\n2025-12-31\n2027-01-01\n",
    )
    assert results["range:d"].failing == 2


@pytest.mark.parametrize(
    "body,message",
    [
        ('type = "nope"', "type must be one of"),
        ('type = "not_null"', "needs column"),
        ('type = "not_null"\ncolumn = "a"\ncolum = "b"', "unknown key 'colum'"),
        ('type = "unique"\ncolumn = "a"\ncolumns = ["a"]', "not both"),
        ('type = "unique"\ncolumns = ["a", "a"]', "same column twice"),
        ('type = "accepted_values"\ncolumn = "a"\nvalues = []', "non-empty list"),
        ('type = "range"\ncolumn = "a"', "needs min, max or both"),
        ('type = "range"\ncolumn = "a"\nmin = 5\nmax = 1', "min is greater than max"),
        ('type = "range"\ncolumn = "a"\nmin = 5\nmax = "z"', "both be numbers or both be text"),
        ('type = "regex"\ncolumn = "a"\npattern = "("', "not a valid regular expression"),
        ('type = "type"\ncolumn = "a"\nis = "uuid"', "is must be one of"),
        ('type = "row_count"\nmin = -1', "whole numbers"),
        ('type = "freshness"\ncolumn = "a"\nmax_age = "soon"', "max_age must be"),
        ('type = "freshness"\ncolumn = "a"\nmax_age = 0', "max_age must be"),
        ('type = "foreign_key"\ncolumn = "a"', "needs ref_table"),
        (
            'type = "foreign_key"\ncolumns = ["a", "b"]\nref_table = "t"\nref_columns = ["x"]',
            "same length",
        ),
        ('type = "conditional"\nwhen = { column = "a" }', "needs a single value"),
        ('type = "conditional"\nwhen = { column = "a", op = "is null" }', "then"),
        (
            'type = "conditional"\nwhen = { column = "a", op = "~" }\nthen = { column = "b" }',
            "op must be one of",
        ),
        ('type = "sql"\nsql = "DELETE FROM data"', "single SELECT"),
        ('type = "sql"\nsql = "SELECT 1; DROP TABLE data"', "single statement"),
        ('type = "not_null"\ncolumn = "a"\nseverity = "fatal"', "severity"),
        ('type = "not_null"\ncolumn = "a"\nmax_failures = -1', "max_failures"),
        ('type = "not_null"\ncolumn = "a"\nmax_failure_rate = 1.5', "max_failure_rate"),
    ],
)
def test_bad_rules_are_rejected_with_a_clear_message(body, message):
    with pytest.raises(ConfigError, match=message):
        parse("[[rules]]\n" + body + "\n")


def test_sql_rule_allows_semicolons_inside_strings():
    rule = parse("[[rules]]\ntype = \"sql\"\nsql = \"SELECT 1 WHERE 'a;b' = 'x';\"\n").rules[0]
    assert rule.params["sql"] == "SELECT 1 WHERE 'a;b' = 'x'"


def test_rule_file_level_errors(tmp_path):
    with pytest.raises(ConfigError, match="no \\[\\[rules\\]\\] blocks"):
        parse("default_table = 'x'\n")
    with pytest.raises(ConfigError, match="unknown top-level key"):
        parse("rulez = 1\n")
    with pytest.raises(ConfigError, match="both named"):
        parse(
            '[[rules]]\nname = "a"\ntype = "row_count"\nmin = 1\n'
            '[[rules]]\nname = "a"\ntype = "row_count"\nmin = 1\n'
        )
    with pytest.raises(ConfigError, match="rule file not found"):
        load_rule_file(str(tmp_path / "missing.toml"))
    with pytest.raises(ConfigError, match="is a folder"):
        load_rule_file(str(tmp_path))
    bad = tmp_path / "bad.toml"
    bad.write_text("[[rules]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_rule_file(str(bad))
    binary = tmp_path / "bin.toml"
    binary.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(ConfigError):
        load_rule_file(str(binary))


def test_unnamed_rules_of_the_same_kind_get_distinct_names():
    rf = parse('[[rules]]\ntype = "row_count"\nmin = 1\n[[rules]]\ntype = "row_count"\nmax = 9\n')
    assert [r.name for r in rf.rules] == ["row_count#1", "row_count#2"]


def test_table_paths_are_relative_to_the_rule_file(tmp_path):
    rules = tmp_path / "conf" / "rules.toml"
    rules.parent.mkdir()
    rules.write_text(
        '[tables.data]\npath = "../d.csv"\n[[rules]]\ntype = "row_count"\nmin = 1\n',
        encoding="utf-8",
    )
    rf = load_rule_file(str(rules))
    assert rf.tables["data"].path == str(tmp_path / "d.csv")


def test_coerce_value_and_parse_age():
    assert coerce_value("42") == 42 and coerce_value("4.5") == 4.5
    assert coerce_value("007") == "007" and coerce_value("abc") == "abc"
    assert coerce_value(True) == "true" and coerce_value(3) == 3
    assert parse_age("36h", "x") == 1.5 and parse_age("7d", "x") == 7
    assert parse_age("90m", "x") == pytest.approx(0.0625) and parse_age(2, "x") == 2.0
    for bad in ("", "5 weeks", -1, True, None):
        with pytest.raises(ConfigError):
            parse_age(bad, "x")
