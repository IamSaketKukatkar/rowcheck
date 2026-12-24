import base64
import csv
import hashlib
import io
import re
import xml.etree.ElementTree as ET

import pytest

from rowcheck import report
from rowcheck.check import RuleResult
from rowcheck.csvsafe import neutralise, rows_to_csv
from rowcheck.diff import diff_profiles
from rowcheck.profile import profile_path

ATTACK = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'


def results():
    return [
        RuleResult("ids present", "not_null", "data", "error", "pass", 0, 10, message="ok"),
        RuleResult(
            name=f"bad {ATTACK} | pipe",
            type="unique",
            table="data",
            severity="error",
            status="fail",
            failing=2,
            total=10,
            sql='SELECT *\nFROM "data"\nWHERE "a" < ?',
            params=[ATTACK],
            message=f"2 of 10 rows fail {ATTACK}",
            sample_columns=["_row", f"col{ATTACK}"],
            sample_rows=[[1, ATTACK], [2, "line\nbreak\x00\x07"]],
            elapsed_ms=12.5,
        ),
        RuleResult("soft", "range", "data", "warn", "warn", 1, 10, message="1 of 10 rows fail"),
        RuleResult("broken", "sql", "data", "error", "error", message="SQL error: no such table"),
    ]


def assert_safe_html(page):
    assert "<script" not in page.lower()
    assert "onerror=alert" not in page.replace("&quot;", '"').split("<main>")[0]
    assert "<img" not in page
    # The only URL in the page is the SVG namespace; nothing is fetched.
    assert set(re.findall(r"https?://[^\"'\s<]+", page)) <= {"http://www.w3.org/2000/svg"}
    assert " style=" not in page and "javascript:" not in page.lower()
    style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
    assert "default-src &#x27;none&#x27;" in csp
    assert f"sha256-{digest}" in csp
    assert "unsafe-inline" not in csp and "script-src" not in csp
    assert ".tw{overflow-x:auto}" in style and "overflow-wrap:anywhere" in style


def test_check_html_escapes_everything_and_has_strict_csp():
    page = report.check_html(results())
    assert_safe_html(page)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert page.count("<div class=tw><table>") == 2


def test_profile_and_diff_html_are_safe_with_hostile_data(make_csv):
    header = f'"{ATTACK.replace(chr(34), chr(34) * 2)}",n'
    old = make_csv(
        "old.csv", header + "\n" + "".join(f"{ATTACK[:9]}{i % 3},{i}\n" for i in range(90))
    )
    new = make_csv(
        "new.csv", header + "\n" + "".join(f"<b>{i % 4}</b>,{i * 3}\n" for i in range(90))
    )
    a, b = profile_path(old), profile_path(new)
    page = report.profile_html(a.data)
    assert_safe_html(page)
    assert "<svg" in page and "<rect" in page
    diff_page = report.diff_html(diff_profiles(a, b))
    assert_safe_html(diff_page)
    assert "&lt;b&gt;" in diff_page


def test_junit_xml_is_well_formed_and_counts_match():
    text = report.check_junit(results())
    root = ET.fromstring(text)
    suite = root.find("testsuite")
    assert suite.attrib["tests"] == "4"
    assert suite.attrib["failures"] == "1" and suite.attrib["errors"] == "1"
    cases = suite.findall("testcase")
    assert len(cases) == 4
    failure = cases[1].find("failure")
    assert ATTACK in failure.attrib["message"]
    assert 'WHERE "a" < ?' in failure.text
    assert cases[2].find("system-out").text.startswith("warning:")
    assert cases[3].find("error") is not None
    assert "\x00" not in text and "\x07" not in text


def test_markdown_escapes_table_breaking_characters():
    text = report.check_markdown(results())
    assert "**FAILED: 4 rules, 1 passed, 1 failed, 1 warnings, 1 could not run**" in text
    row = next(line for line in text.splitlines() if line.startswith("| fail"))
    assert "\\|" in row and "&lt;script&gt;" in row
    assert "<script>" not in text.replace("```sql", "")
    assert "```sql" in text


def test_text_report_shows_sql_and_samples():
    text = report.check_text(results(), show_sql=True)
    assert "FAIL " in text and "WARN " in text and "ERROR" in text
    assert 'WHERE "a" < ?' in text and "-- parameters:" in text
    assert "line\\nbreak\\x00\\x07" in text  # control characters shown, not printed
    assert text.rstrip().endswith("1 could not run")


@pytest.mark.parametrize(
    "cell,expected",
    [
        ("=1+1", "'=1+1"),
        ("+1+cmd|' /C calc'!A0", "'+1+cmd|' /C calc'!A0"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1:A9)", "'@SUM(A1:A9)"),
        ("\t=1", "'\t=1"),
        ("\r=1", "'\r=1"),
        ("-12.5", "-12.5"),
        ("+7", "+7"),
        ("-1e-3", "-1e-3"),
        ("plain", "plain"),
        ("a=b", "a=b"),
        ("", ""),
        (None, None),
        (42, 42),
        (-3.5, -3.5),
        (b"\x00\x01", "<blob 2 bytes>"),
    ],
)
def test_formula_guard(cell, expected):
    assert neutralise(cell) == expected


def test_rows_to_csv_round_trips_and_guards_headers_too():
    text = rows_to_csv(["=evil", "b"], [['=HYPERLINK("http://x")', 'quo"te, comma'], [None, 5]])
    assert text.endswith("\r\n")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert rows == [["'=evil", "b"], ['\'=HYPERLINK("http://x")', 'quo"te, comma'], ["", "5"]]


def test_number_and_size_formatting():
    assert report.fmt_num(1234567) == "1,234,567"
    assert report.fmt_num(2.0) == "2" and report.fmt_num(0.123456) == "0.1235"
    assert report.fmt_num(None) == "-" and report.fmt_num(float("inf")) == "inf"
    assert report.fmt_bytes(512) == "512 bytes" and report.fmt_bytes(1536) == "1.5 KB"
    assert report.fmt_pct(0) == "0%" and report.fmt_pct(0.00001) == "<0.01%"
    assert report.cell_text("x" * 200, 10) == "x" * 9 + "…"
