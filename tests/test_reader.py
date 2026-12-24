import os
import sys

import pytest

from rowcheck.errors import ConfigError, InputError
from rowcheck.reader import (
    clean_header,
    open_reader,
    quote_ident,
    sniff_delimiter,
    sniff_encoding,
    sniff_line_endings,
)


def read_all(path, **kw):
    with open_reader(path, **kw) as reader:
        rows = [row for chunk in reader.chunks(2) for row in chunk]
        return reader, rows


@pytest.mark.parametrize(
    "text,expected",
    [
        ("a,b,c\n1,2,3\n", ","),
        ("a;b;c\n1,5;2;3\n", ";"),
        ("a\tb\n1,000\t2\n", "\t"),
        ("a|b|c\nx,y|2|3\n", "|"),
        ('name,note\n"Doe; John","a;b;c"\n', ","),
        ("only\none\ncolumn\n", ","),
        ("", ","),
    ],
)
def test_sniff_delimiter(text, expected):
    assert sniff_delimiter(text) == expected


def test_sniff_delimiter_ignores_cut_off_last_record():
    text = "a;b\n1;2\n3;4\n5,6,7,8,9,10"
    assert sniff_delimiter(text, complete=False) == ";"


def test_sniff_encoding():
    assert sniff_encoding(b"\xef\xbb\xbfa,b") == ("utf-8-sig", True)
    assert sniff_encoding("a,b".encode("utf-16")) == ("utf-16", True)
    assert sniff_encoding("naïve 🚕".encode()) == ("utf-8", False)
    assert sniff_encoding("café, olé".encode("cp1252")) == ("cp1252", False)
    assert sniff_encoding("café".encode("cp1252"), complete=True) == ("cp1252", False)
    # A multi-byte character cut in half at the end of the sample is still UTF-8.
    assert sniff_encoding("é".encode()[:1]) == ("utf-8", False)


def test_sniff_line_endings():
    assert sniff_line_endings("a\r\nb\r\n") == "CRLF"
    assert sniff_line_endings("a\nb\n") == "LF"
    assert sniff_line_endings("a\rb\r") == "CR"
    assert sniff_line_endings("a\r\nb\n").startswith("mixed")
    assert sniff_line_endings("a") == "none"


def test_crlf_and_bom_do_not_leak_into_values(make_csv):
    path = make_csv("win.csv", "﻿id,name\r\n1,Ana\r\n2,Bo\r\n")
    reader, rows = read_all(path)
    assert reader.columns == ["id", "name"]
    assert rows == [["1", "Ana"], ["2", "Bo"]]
    assert reader.info.bom and reader.info.line_endings == "CRLF"
    assert reader.info.encoding == "utf-8 (with BOM)"


def test_utf16_file(make_csv):
    path = make_csv("u16.csv", "id,city\n1,Zürich\n", encoding="utf-16")
    reader, rows = read_all(path)
    assert rows == [["1", "Zürich"]]


def test_cp1252_file_is_decoded(make_csv):
    path = make_csv("latin.csv", "id,city\n1,Málaga\n", encoding="cp1252")
    reader, rows = read_all(path)
    assert reader.info.encoding == "cp1252"
    assert rows == [["1", "Málaga"]]


def test_unicode_and_emoji_round_trip(make_csv):
    path = make_csv("emoji.csv", "id,note\n1,héllo 🚕 नमस्ते\n")
    _, rows = read_all(path)
    assert rows == [["1", "héllo 🚕 नमस्ते"]]


def test_quoted_newline_and_delimiter_stay_in_one_cell(make_csv):
    path = make_csv("q.csv", 'id,note\r\n1,"line one\r\nline two, with comma"\r\n2,x\r\n')
    reader, rows = read_all(path)
    assert rows[0] == ["1", "line one\r\nline two, with comma"]
    assert reader.rows == 2


def test_ragged_rows_are_padded_cut_and_counted(make_csv):
    path = make_csv("ragged.csv", "a,b,c\n1,2,3\n4,5\n6,7,8,9\n\n10,11,12\n")
    reader, rows = read_all(path)
    assert rows == [["1", "2", "3"], ["4", "5", ""], ["6", "7", "8"], ["10", "11", "12"]]
    assert (reader.short_rows, reader.long_rows, reader.blank_lines) == (1, 1, 1)
    assert reader.ragged_examples[0] == {"line": 3, "fields": 2, "expected": 3}


def test_header_only_file_has_zero_rows(make_csv):
    reader, rows = read_all(make_csv("h.csv", "a,b\n"))
    assert reader.columns == ["a", "b"] and rows == [] and reader.rows == 0


def test_empty_file_is_a_clear_error(make_csv):
    with pytest.raises(InputError, match="empty"):
        open_reader(make_csv("empty.csv", ""))


def test_missing_file_and_folder(tmp_path):
    with pytest.raises(InputError, match="file not found"):
        open_reader(str(tmp_path / "nope.csv"))
    with pytest.raises(InputError, match="is a folder"):
        open_reader(str(tmp_path))


@pytest.mark.skipif(sys.platform == "win32", reason="chmod cannot remove read access on Windows")
def test_permission_denied(make_csv):
    path = make_csv("secret.csv", "a\n1\n")
    os.chmod(path, 0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("running as a user that ignores file permissions")
        with pytest.raises(InputError, match="permission denied"):
            open_reader(path)
    finally:
        os.chmod(path, 0o600)


def test_clean_header_fixes_empty_and_duplicate_names():
    names, notes = clean_header(["id", "", " name ", "id", "id"])
    assert names == ["id", "column_2", "name", "id_2", "id_3"]
    assert len(notes) == 4


def test_field_larger_than_cap_is_a_one_line_error(make_csv):
    path = make_csv("big.csv", "a,b\n1," + "x" * 1_100_000 + "\n")
    with open_reader(path) as reader, pytest.raises(InputError, match="line 2"):
        list(reader.chunks())


def test_explicit_delimiter_and_encoding(make_csv):
    path = make_csv("x.csv", "a:b\n1:2\n")
    _, rows = read_all(path, delimiter=":")
    assert rows == [["1", "2"]]
    with pytest.raises(ConfigError, match="unknown encoding"):
        open_reader(path, encoding="klingon")
    with pytest.raises(ConfigError, match="single character"):
        open_reader(path, delimiter="::")


def test_undecodable_bytes_become_replacement_characters(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_bytes(b"a,b\n" + b"ok,fine\n" * 5 + b"1,\xff\xfe\n")
    _, rows = read_all(str(path), encoding="utf-8")
    assert rows[-1] == ["1", "��"]


def test_sqlite_table_is_read_as_text(make_db):
    path = make_db(
        "d.db",
        "CREATE TABLE t (id INTEGER, price REAL, name TEXT, raw BLOB);"
        "INSERT INTO t VALUES (1, 2.5, 'a', x'00ff'), (2, NULL, NULL, NULL);",
    )
    reader, rows = read_all(path)
    assert reader.info.kind == "sqlite" and reader.info.table == "t"
    assert rows == [["1", "2.5", "a", "<blob 2 bytes>"], ["2", None, None, None]]


def test_sqlite_with_several_tables_needs_a_choice(make_db):
    path = make_db("two.db", "CREATE TABLE a (x); CREATE TABLE b (y);")
    with pytest.raises(InputError, match="pick one with --table"):
        open_reader(path)
    with pytest.raises(InputError, match="no table named"):
        open_reader(path, table="c")
    reader, _ = read_all(path, table="b")
    assert reader.columns == ["y"]


def test_table_option_rejected_for_csv(make_csv):
    with pytest.raises(ConfigError, match="only applies to SQLite"):
        open_reader(make_csv("a.csv", "a\n1\n"), table="t")


def test_quote_ident():
    assert quote_ident("plain") == '"plain"'
    assert quote_ident('we"ird') == '"we""ird"'
    for bad in ("", "nul\x00byte", None):
        with pytest.raises(ConfigError):
            quote_ident(bad)
