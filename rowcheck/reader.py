"""Open a CSV file or a SQLite table and hand out rows in chunks.

Nothing here reads the whole file: a CSV is sniffed from its first 256 KB and
then streamed, so memory does not grow with file size.
"""

from __future__ import annotations

import codecs
import csv
import os
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from rowcheck.errors import ConfigError, InputError
from rowcheck.sqltext import select

SNIFF_BYTES = 262_144
MAX_FIELD_CHARS = 1_048_576
SQLITE_MAGIC = b"SQLite format 3\x00"
DELIMITERS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}

csv.field_size_limit(MAX_FIELD_CHARS)


@dataclass
class SourceInfo:
    """What we learned about a data source before reading any rows."""

    path: str
    kind: str  # "csv" or "sqlite"
    size_bytes: int
    table: str | None = None
    encoding: str | None = None
    bom: bool = False
    delimiter: str | None = None
    line_endings: str | None = None


@dataclass
class Reader:
    """A stream of rows plus counters for the oddities met on the way."""

    info: SourceInfo
    columns: list[str] = field(default_factory=list)
    header_fixes: list[str] = field(default_factory=list)
    rows: int = 0
    short_rows: int = 0
    long_rows: int = 0
    blank_lines: int = 0
    ragged_examples: list[dict] = field(default_factory=list)
    _handle: object = None
    _rows: object = None
    _conn: sqlite3.Connection | None = None

    def __enter__(self) -> Reader:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def chunks(self, size: int = 10_000) -> Iterator[list[list]]:
        """Yield lists of rows; every row has exactly ``len(self.columns)`` cells."""
        if self.info.kind == "sqlite":
            yield from self._sqlite_chunks(size)
        else:
            yield from self._csv_chunks(size)

    def _csv_chunks(self, size: int) -> Iterator[list[list]]:
        width = len(self.columns)
        reader = self._rows
        chunk: list[list] = []
        try:
            for row in reader:
                n = len(row)
                if n != width:
                    if n == 0 or (n == 1 and not row[0].strip()):
                        self.blank_lines += 1
                        continue
                    if n < width:
                        self.short_rows += 1
                        row.extend([""] * (width - n))
                    else:
                        self.long_rows += 1
                        del row[width:]
                    if len(self.ragged_examples) < 5:
                        self.ragged_examples.append(
                            {"line": reader.line_num, "fields": n, "expected": width}
                        )
                chunk.append(row)
                if len(chunk) >= size:
                    self.rows += len(chunk)
                    yield chunk
                    chunk = []
        except csv.Error as exc:
            raise InputError(
                f"{self.info.path}: line {reader.line_num}: cannot parse CSV ({exc})"
            ) from None
        if chunk:
            self.rows += len(chunk)
            yield chunk

    def _sqlite_chunks(self, size: int) -> Iterator[list[list]]:
        cursor = self._conn.execute(select("*", quote_ident(self.info.table)))
        while True:
            rows = cursor.fetchmany(size)
            if not rows:
                return
            self.rows += len(rows)
            yield [[_to_text(v) for v in row] for row in rows]


def _to_text(value: object) -> str | None:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bytes):
        return f"<blob {len(value)} bytes>"
    return repr(value) if isinstance(value, float) else str(value)


def quote_ident(name: str) -> str:
    """Quote a table or column name for SQL: wrap in ``"`` and double any ``"``."""
    if not isinstance(name, str) or not name:
        raise ConfigError("a table or column name must be a non-empty string")
    if "\x00" in name:
        raise ConfigError("a table or column name cannot contain a NUL character")
    return '"' + name.replace('"', '""') + '"'


def check_readable_file(path: str) -> int:
    """Return the file size, or raise a one-line :class:`InputError`."""
    if os.path.isdir(path):
        raise InputError(f"{path}: is a folder, not a file")
    try:
        return os.stat(path).st_size
    except FileNotFoundError:
        raise InputError(f"{path}: file not found") from None
    except OSError as exc:
        raise InputError(f"{path}: cannot read file ({exc.strerror or exc})") from None


def is_sqlite(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == SQLITE_MAGIC
    except PermissionError:
        raise InputError(f"{path}: permission denied") from None
    except OSError as exc:
        raise InputError(f"{path}: cannot read file ({exc.strerror or exc})") from None


def sqlite_uri(path: str) -> str:
    """A read-only ``file:`` URI for a database path (works on Windows too)."""
    return Path(path).resolve().as_uri() + "?mode=ro"


def sniff_encoding(sample: bytes, complete: bool = False) -> tuple[str, bool]:
    """Guess the text encoding from the first bytes: ``(codec name, has BOM)``.

    ``complete`` says the sample is the whole file, so it cannot end in the
    middle of a character.
    """
    if sample.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", True
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16", True
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        # A multi-byte character cut off at the end of a partial sample is fine.
        decoder.decode(sample, final=complete)
    except UnicodeDecodeError:
        return "cp1252", False
    return "utf-8", False


def sniff_delimiter(text: str, complete: bool = True) -> str:
    """Pick the delimiter that splits most records into the same number of fields.

    Delimiters inside double quotes are ignored. ``complete`` says whether
    ``text`` ends at a record boundary; if not, the last record is dropped.
    """
    fresh = dict.fromkeys(DELIMITERS, 0)
    records: list[dict[str, int]] = []
    counts = dict(fresh)
    in_quotes = False
    seen_any = False
    for ch in text:
        if ch == '"':
            in_quotes = not in_quotes
            seen_any = True
        elif in_quotes:
            continue
        elif ch in ("\n", "\r"):
            if seen_any:
                records.append(counts)
                if len(records) >= 200:
                    break
            counts = dict(fresh)
            seen_any = False
        else:
            seen_any = True
            if ch in counts:
                counts[ch] += 1
    else:
        if seen_any and (complete or not records):
            records.append(counts)
    best, best_score = ",", (0.0, 0)
    for cand in DELIMITERS:
        per_record = Counter(r[cand] for r in records)
        per_record.pop(0, None)
        if not per_record:
            continue
        mode, hits = per_record.most_common(1)[0]
        score = (hits / len(records), mode)
        if score > best_score:
            best, best_score = cand, score
    return best


def sniff_line_endings(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    kinds = [name for name, n in (("CRLF", crlf), ("LF", lf), ("CR", cr)) if n]
    if not kinds:
        return "none"
    return kinds[0] if len(kinds) == 1 else "mixed (" + ", ".join(kinds) + ")"


def clean_header(raw: list[str]) -> tuple[list[str], list[str]]:
    """Make column names non-empty and unique; return ``(names, notes)``."""
    names: list[str] = []
    notes: list[str] = []
    seen: set[str] = set()
    for i, cell in enumerate(raw, start=1):
        name = cell.lstrip("\ufeff").strip().replace("\x00", "")
        if name != cell:
            notes.append(f"column {i}: removed surrounding spaces from the name {cell!r}")
        if not name:
            name = f"column_{i}"
            notes.append(f"column {i}: empty name, called it {name!r}")
        base, n = name, 2
        while name in seen:
            name = f"{base}_{n}"
            n += 1
        if name != base:
            notes.append(f"column {i}: duplicate name {base!r}, renamed to {name!r}")
        seen.add(name)
        names.append(name)
    return names, notes


def list_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def resolve_sqlite_table(conn: sqlite3.Connection, path: str, table: str | None) -> str:
    tables = list_tables(conn)
    if table is None:
        if len(tables) == 1:
            return tables[0]
        if not tables:
            raise InputError(f"{path}: the database has no tables")
        raise InputError(
            f"{path}: the database has {len(tables)} tables, pick one with --table "
            f"({', '.join(tables[:10])})"
        )
    if table not in tables:
        raise InputError(f"{path}: no table named {table!r} (found: {', '.join(tables[:10])})")
    return table


def open_reader(
    path: str,
    table: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
) -> Reader:
    """Open ``path`` as CSV or SQLite (decided by the file's first bytes)."""
    size = check_readable_file(path)
    if is_sqlite(path):
        return _open_sqlite(path, size, table)
    if table is not None:
        raise ConfigError(f"{path}: --table only applies to SQLite databases")
    return _open_csv(path, size, encoding, delimiter)


def _open_sqlite(path: str, size: int, table: str | None) -> Reader:
    try:
        conn = sqlite3.connect(sqlite_uri(path), uri=True)
        name = resolve_sqlite_table(conn, path, table)
        cursor = conn.execute(select("*", quote_ident(name), tail="LIMIT 0"))
    except sqlite3.Error as exc:
        raise InputError(f"{path}: cannot open SQLite database ({exc})") from None
    columns = [d[0] for d in cursor.description]
    info = SourceInfo(path=path, kind="sqlite", size_bytes=size, table=name)
    return Reader(info=info, columns=columns, _conn=conn)


def _open_csv(path: str, size: int, encoding: str | None, delimiter: str | None) -> Reader:
    if delimiter is not None and len(delimiter) != 1:
        raise ConfigError("the delimiter must be a single character")
    try:
        with open(path, "rb") as f:
            sample = f.read(SNIFF_BYTES)
    except PermissionError:
        raise InputError(f"{path}: permission denied") from None
    except OSError as exc:
        raise InputError(f"{path}: cannot read file ({exc.strerror or exc})") from None
    complete = len(sample) < SNIFF_BYTES
    sniffed, bom = sniff_encoding(sample, complete)
    if encoding is None:
        encoding = sniffed
    else:
        try:
            codecs.lookup(encoding)
        except LookupError:
            raise ConfigError(f"unknown encoding {encoding!r}") from None
    text = sample.decode(encoding, errors="replace")
    if delimiter is None:
        delimiter = sniff_delimiter(text, complete)
    info = SourceInfo(
        path=path,
        kind="csv",
        size_bytes=size,
        encoding="utf-8 (with BOM)" if encoding == "utf-8-sig" else encoding,
        bom=bom,
        delimiter=delimiter,
        line_endings=sniff_line_endings(text),
    )
    # newline="" lets the csv module see \r\n, \r and \n itself, so a line
    # break inside a quoted cell survives. Undecodable bytes become U+FFFD.
    handle = open(path, encoding=encoding, errors="replace", newline="")  # noqa: SIM115
    rows = csv.reader(handle, delimiter=delimiter)
    try:
        header = next(rows)
    except StopIteration:
        handle.close()
        raise InputError(f"{path}: the file is empty (no header row)") from None
    except csv.Error as exc:
        handle.close()
        raise InputError(f"{path}: line 1: cannot parse CSV ({exc})") from None
    columns, notes = clean_header(header)
    return Reader(info=info, columns=columns, header_fixes=notes, _handle=handle, _rows=rows)
