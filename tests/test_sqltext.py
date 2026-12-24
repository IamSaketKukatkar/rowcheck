"""The SQL text helpers, and the two rules they promise to keep."""

from __future__ import annotations

import sqlite3

from rowcheck import sqltext
from rowcheck.reader import quote_ident


def test_select_puts_each_clause_on_its_own_line():
    sql = sqltext.select("*", '"t"', '"a" > ?', "LIMIT ?")
    assert sql == 'SELECT *\nFROM "t"\nWHERE "a" > ?\nLIMIT ?'


def test_select_without_where_or_tail():
    assert sqltext.select("COUNT(*)", '"t"') == 'SELECT COUNT(*)\nFROM "t"'


def test_count_and_first_rows_wrap_the_query_unchanged():
    inner = sqltext.select("*", '"t"')
    assert inner in sqltext.count_of(inner)
    assert sqltext.first_rows(inner).endswith("LIMIT ?")


def test_helpers_run_against_a_hostile_table_name():
    # A name full of SQL stays a name once it has been through quote_ident.
    name = 'x"; DROP TABLE keep; --'
    table = quote_ident(name)
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE keep (a)")
    con.execute(f"CREATE TABLE {table} (a, b)")
    con.execute(sqltext.insert_row(table, 2), (1, "it's"))
    con.execute(sqltext.insert_row(table, 2), (2, "two"))
    query = sqltext.select("*", table, '"a" >= ?')
    assert con.execute(sqltext.count_of(query), (1,)).fetchone()[0] == 2
    assert con.execute(sqltext.first_rows(query), (1, 1)).fetchall() == [(1, "it's")]
    assert con.execute("SELECT COUNT(*) FROM keep").fetchone()[0] == 0
    con.close()


def test_integers_to_text_only_touches_whole_numbers():
    con = sqlite3.connect(":memory:")
    con.execute('CREATE TABLE "t" ("zip")')
    con.executemany('INSERT INTO "t" VALUES (?)', [(10001,), ("00501",), (None,), (1.5,)])
    con.execute(sqltext.integers_to_text('"t"', '"zip"'))
    kinds = [row[0] for row in con.execute('SELECT typeof("zip") FROM "t" ORDER BY rowid')]
    assert kinds == ["text", "text", "null", "real"]
    con.close()


def test_subquery_is_indented_and_bracketed():
    assert sqltext.subquery("SELECT 1\nFROM t") == "(\n  SELECT 1\n  FROM t\n)"
