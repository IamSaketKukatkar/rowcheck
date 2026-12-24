import csv
import json
import sqlite3
import tomllib
import xml.etree.ElementTree as ET

import pytest

from rowcheck import __version__, cli

from .conftest import EXAMPLES

TRIPS = str(EXAMPLES / "yellow_tripdata_2026-09_sample.csv")
TRIPS_OLD = str(EXAMPLES / "yellow_tripdata_2026-08_sample.csv")
ZONES = str(EXAMPLES / "taxi_zone_lookup.csv")
RULES = str(EXAMPLES / "taxi_rules.toml")


def run_cli(capsys, *argv):
    code = cli.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"rowcheck {__version__}"


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["nonsense"],
        ["profile"],
        ["check", "x.csv"],
        ["check", "x.csv", "--rules", "r.toml", "--sample", "-1"],
        ["check", "x.csv", "--rules", "r.toml", "--sample", "many"],
        ["check", "x.csv", "--rules", "r.toml", "--timeout", "0"],
        ["check", "x.csv", "--rules", "r.toml", "--timeout", "nan"],
        ["check", "x.csv", "--rules", "r.toml", "--max-failed-rows", "0"],
        ["check", "x.csv", "--rules", "r.toml", "--now", "yesterday"],
        ["profile", "x.csv", "--delimiter", "ab"],
        ["diff", "a.csv", "b.csv", "--fail-on", "sometimes"],
        ["diff", "a.csv", "b.csv", "--timeout", "-5"],
    ],
)
def test_usage_errors_exit_2(capsys, argv):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_missing_file_is_one_line_on_stderr(capsys, tmp_path):
    code, out, err = run_cli(capsys, "profile", tmp_path / "nope.csv")
    assert code == 2 and out == ""
    assert err.count("\n") == 1 and err.startswith("rowcheck: error: ") and "file not found" in err


def test_profile_text_json_and_reports_on_real_sample(capsys, tmp_path):
    code, out, _ = run_cli(capsys, "profile", TRIPS)
    assert code == 0 and "2,000 rows, 21 columns" in out and "[21] request_source  string" in out
    code, out, _ = run_cli(
        capsys, "profile", TRIPS, "--json", "--html", tmp_path / "p.html", "--md", tmp_path / "p.md"
    )
    data = json.loads(out)
    assert data["rows"] == 2000 and len(data["columns"]) == 21
    assert (tmp_path / "p.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    assert "| # | column |" in (tmp_path / "p.md").read_text(encoding="utf-8")


def test_profile_html_to_stdout_replaces_text(capsys):
    code, out, _ = run_cli(capsys, "profile", ZONES, "--html", "-")
    assert code == 0 and out.startswith("<!doctype html>") and out.count("<!doctype") == 1


def test_two_outputs_to_stdout_is_refused(capsys):
    code, _, err = run_cli(capsys, "profile", ZONES, "--html", "-", "--md", "-")
    assert code == 2 and "only one output" in err


def test_profile_null_word_and_delimiter_flags(capsys, make_csv):
    path = make_csv("p.csv", "a|b\n1|unknown\n2|x\n")
    code, out, _ = run_cli(
        capsys, "profile", path, "--null", "unknown", "--delimiter", "pipe", "--json"
    )
    cols = {c["name"]: c for c in json.loads(out)["columns"]}
    assert code == 0 and cols["b"]["null_count"] == 1


def test_suggest_then_check_passes(capsys, tmp_path):
    rules = tmp_path / "rules.toml"
    assert run_cli(capsys, "suggest", TRIPS, "--name", "trips", "--out", rules)[0] == 0
    assert tomllib.loads(rules.read_text(encoding="utf-8"))["default_table"] == "trips"
    code, out, _ = run_cli(capsys, "check", TRIPS, "--rules", rules)
    assert code == 0 and "PASSED:" in out


def test_check_real_sample_with_example_rules(capsys, tmp_path):
    failed = tmp_path / "failed"
    code, out, err = run_cli(
        capsys,
        "check",
        TRIPS,
        "--rules",
        RULES,
        "--now",
        "2026-10-05",
        "--junit",
        tmp_path / "j.xml",
        "--html",
        tmp_path / "r.html",
        "--md",
        tmp_path / "r.md",
        "--failed-rows",
        failed,
        "--show-sql",
    )
    assert code == 1 and err == ""
    assert "FAILED:" in out and "LEFT JOIN" in out and "PARTITION BY" in out
    suite = ET.parse(tmp_path / "j.xml").getroot().find("testsuite")
    assert int(suite.attrib["failures"]) >= 1 and suite.attrib["errors"] == "0"
    assert "Content-Security-Policy" in (tmp_path / "r.html").read_text(encoding="utf-8")
    exported = sorted(failed.glob("*.csv"))
    assert exported and all(p.name[:2].isdigit() for p in exported)
    with open(exported[0], encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "_row" and len(rows) > 1


def test_check_json_output(capsys):
    code, out, _ = run_cli(
        capsys, "check", TRIPS, "--rules", RULES, "--now", "2026-10-05", "--json"
    )
    payload = json.loads(out)
    assert code == 1
    assert payload["summary"]["total"] == len(payload["results"])
    assert payload["tables"]["zones"]["rows_loaded"] == 265
    assert all("sql" in r and "params" in r for r in payload["results"])


def test_check_with_ref_flag_and_sqlite_reference(capsys, make_csv, tmp_path):
    db = tmp_path / "ref.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE people (id INTEGER PRIMARY KEY); INSERT INTO people VALUES (1),(2);"
    )
    conn.close()
    rules = tmp_path / "r.toml"
    rules.write_text(
        '[[rules]]\ntype = "foreign_key"\ncolumn = "person"\n'
        'ref_table = "people"\nref_column = "id"\n',
        encoding="utf-8",
    )
    data = make_csv("d.csv", "person\r\n1\r\n2\r\n")
    assert run_cli(capsys, "check", data, "--rules", rules, "--ref", f"people={db}")[0] == 0
    bad = make_csv("bad.csv", "person\n1\n3\n")
    code, out, _ = run_cli(capsys, "check", bad, "--rules", rules, "--ref", f"people={db}")
    assert code == 1 and "1 of 2 rows fail" in out
    code, _, err = run_cli(capsys, "check", bad, "--rules", rules, "--ref", "people")
    assert code == 2 and "NAME=PATH" in err


def test_check_tables_from_rule_file_without_data_argument(capsys, tmp_path, make_csv):
    make_csv("orders.csv", "id\n1\n2\n")
    rules = tmp_path / "r.toml"
    rules.write_text(
        'default_table = "orders"\n[tables.orders]\npath = "orders.csv"\n'
        '[[rules]]\ntype = "unique"\ncolumn = "id"\n',
        encoding="utf-8",
    )
    assert run_cli(capsys, "check", "--rules", rules)[0] == 0
    rules.write_text('[[rules]]\ntype = "row_count"\nmin = 1\n', encoding="utf-8")
    code, _, err = run_cli(capsys, "check", "--rules", rules)
    assert code == 2 and "no data file given" in err


def test_check_bad_rule_file_and_bad_report_path(capsys, tmp_path, make_csv):
    data = make_csv("d.csv", "a\n1\n")
    bad = tmp_path / "bad.toml"
    bad.write_text("this is not toml = = =\n", encoding="utf-8")
    code, _, err = run_cli(capsys, "check", data, "--rules", bad)
    assert code == 2 and "not valid TOML" in err and err.count("\n") == 1
    good = tmp_path / "good.toml"
    good.write_text('[[rules]]\ntype = "row_count"\nmin = 1\n', encoding="utf-8")
    code, _, err = run_cli(
        capsys, "check", data, "--rules", good, "--html", tmp_path / "no" / "such" / "r.html"
    )
    assert code == 2 and "folder does not exist" in err
    code, _, err = run_cli(capsys, "check", data, "--rules", good, "--failed-rows", data)
    assert code == 2 and "needs a folder" in err


def test_failed_rows_export_is_formula_safe(capsys, tmp_path, make_csv):
    data = make_csv(
        "d.csv", 'id,note\n1,"=HYPERLINK(""http://evil.example"",""x"")"\n2,@cmd\n3,fine\n'
    )
    rules = tmp_path / "r.toml"
    rules.write_text(
        '[[rules]]\nname = "../../etc/passwd"\ntype = "accepted_values"\ncolumn = "note"\n'
        'values = ["fine"]\n',
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    assert run_cli(capsys, "check", data, "--rules", rules, "--failed-rows", out_dir)[0] == 1
    files = list(out_dir.iterdir())
    assert [f.name for f in files] == ["01-etc-passwd.csv"]  # the rule name cannot leave the folder
    with open(files[0], encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[1][2].startswith("'=HYPERLINK") and rows[2][2] == "'@cmd"


def test_diff_real_samples_and_gate(capsys, tmp_path):
    code, out, _ = run_cli(capsys, "diff", TRIPS_OLD, TRIPS)
    assert code == 0 and "rows: 2,000 -> 2,000" in out and "How to read this" in out
    code, out, _ = run_cli(
        capsys, "diff", TRIPS_OLD, TRIPS, "--json", "--html", tmp_path / "d.html"
    )
    data = json.loads(out)
    assert len(data["columns"]) == 21 and data["key_diff"] is None
    assert (tmp_path / "d.html").exists()
    assert run_cli(capsys, "diff", TRIPS, TRIPS, "--fail-on", "moderate")[0] == 0


def test_diff_with_key_and_fail_on(capsys, make_csv):
    old = make_csv("old.csv", "id,v\n" + "".join(f"{i},{i % 5}\n" for i in range(300)))
    new = make_csv("new.csv", "id,v\n" + "".join(f"{i},{i % 5 + 40}\n" for i in range(10, 320)))
    code, out, _ = run_cli(capsys, "diff", old, new, "--key", "id", "--fail-on", "major")
    assert code == 1
    assert "rows added: 20   rows removed: 10   rows changed: 290" in out
    code, _, err = run_cli(capsys, "diff", old, new, "--key", "nope")
    assert code == 2 and "no column 'nope'" in err
    code, _, err = run_cli(capsys, "diff", old, new, "--key", ",")
    assert code == 2


def test_ctrl_c_exits_130(capsys, monkeypatch):
    def interrupted(args):
        raise KeyboardInterrupt

    monkeypatch.setitem(cli.COMMANDS, "profile", interrupted)
    code, _, err = run_cli(capsys, "profile", ZONES)
    assert code == 130 and "interrupted" in err


def test_crlf_file_with_bom_checks_cleanly(capsys, make_csv, tmp_path):
    data = make_csv("win.csv", "﻿id,name\r\n1,Ana\r\n2,Bo\r\n")
    rules = tmp_path / "r.toml"
    rules.write_text(
        '[[rules]]\ntype = "unique"\ncolumn = "id"\n'
        '[[rules]]\ntype = "regex"\ncolumn = "name"\npattern = "^[A-Za-z]+$"\n',
        encoding="utf-8",
    )
    code, out, _ = run_cli(capsys, "check", data, "--rules", rules)
    assert code == 0 and "2 passed" in out


def test_write_output_is_atomic_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "out.txt"
    cli.write_output(str(target), "first\r\n")
    cli.write_output(str(target), "second\r\n")
    assert target.read_bytes() == b"second\r\n"
    assert [p.name for p in tmp_path.iterdir()] == ["out.txt"]
