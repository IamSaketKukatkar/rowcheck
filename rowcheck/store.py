"""Put every table a check needs behind one read-only SQLite connection.

CSV files are loaded into a temporary SQLite database file. Existing SQLite
databases are attached read-only. The connection that runs the checks is
opened with ``mode=ro`` and has an *authorizer* that refuses everything except
reading, so a rule (including a hand-written SQL rule) cannot change data,
attach files or load extensions.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass

from rowcheck.errors import ConfigError, InputError
from rowcheck.reader import (
    check_readable_file,
    is_sqlite,
    open_reader,
    quote_ident,
    resolve_sqlite_table,
    sqlite_uri,
)

MAX_COLUMNS = 2000
INT_RE = re.compile(r"-?(?:0|[1-9]\d{0,17})")
REAL_RE = re.compile(r"-?(?:(?:0|[1-9]\d*)\.\d*|\.\d+)(?:[eE][+-]?\d+)?")
_CACHE_LIMIT = 200_000

# SQL functions a rule may call. Anything else is refused by the authorizer.
ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "avg",
        "changes",
        "char",
        "coalesce",
        "concat",
        "concat_ws",
        "count",
        "cume_dist",
        "date",
        "datetime",
        "dense_rank",
        "first_value",
        "format",
        "glob",
        "group_concat",
        "hex",
        "ifnull",
        "iif",
        "instr",
        "julianday",
        "lag",
        "last_value",
        "lead",
        "length",
        "like",
        "lower",
        "ltrim",
        "max",
        "min",
        "nth_value",
        "ntile",
        "nullif",
        "percent_rank",
        "printf",
        "quote",
        "rank",
        "regexp",
        "replace",
        "round",
        "row_number",
        "rtrim",
        "sign",
        "strftime",
        "string_agg",
        "substr",
        "substring",
        "sum",
        "time",
        "total",
        "trim",
        "typeof",
        "unicode",
        "unixepoch",
        "upper",
        "json",
        "json_extract",
        "json_valid",
        "json_type",
        "json_array_length",
        "ceil",
        "ceiling",
        "floor",
        "ln",
        "log",
        "log10",
        "log2",
        "exp",
        "power",
        "pow",
        "sqrt",
        "mod",
        "trunc",
    }
)


@dataclass
class TableInfo:
    name: str
    columns: list[str]
    source: str
    has_rowid: bool
    rows_loaded: int | None = None
    short_rows: int = 0
    long_rows: int = 0


class QueryTimeout(Exception):
    """A query ran longer than the allowed time."""


def make_converter(null_values: frozenset[str]):
    """Return a function that turns one CSV cell into a SQLite value.

    * a cell listed in ``null_values`` (by default only the empty cell) -> NULL
    * a whole number written the normal way (no leading zeros) -> INTEGER
    * a decimal number written the normal way -> REAL
    * anything else stays TEXT, exactly as written

    ``007`` and ``1e5`` stay text on purpose: turning a postcode or an ID into
    a number would silently change it. (After loading, a column that contains
    any zero-padded value like ``007`` is made text as a whole, see
    ``_keep_zero_padded_columns_as_text``.) Because the table columns are declared
    without a type, SQLite stores each value as given, and ``typeof(col)``
    then tells a rule what every single cell really is.
    """
    cache: dict[str, object] = {}
    int_match, real_match = INT_RE.fullmatch, REAL_RE.fullmatch

    def convert(cell: str) -> object:
        try:
            return cache[cell]
        except KeyError:
            pass
        if cell in null_values:
            value: object = None
        elif int_match(cell):
            value = int(cell)
        elif real_match(cell):
            value = float(cell)
        else:
            value = cell
        if len(cache) >= _CACHE_LIMIT:
            cache.clear()
        cache[cell] = value
        return value

    return convert


class Workspace:
    """A temporary database with every table the rules mention."""

    def __init__(self, null_values: frozenset[str] = frozenset({""})) -> None:
        self.null_values = null_values
        self.tables: dict[str, TableInfo] = {}
        self._dir = tempfile.mkdtemp(prefix="rowcheck-")
        self._db_path = os.path.join(self._dir, "work.sqlite")
        self._attached: list[tuple[str, str, str, str]] = []  # alias, path, table, name
        self._loader: sqlite3.Connection | None = sqlite3.connect(self._db_path)
        self._loader.execute("PRAGMA journal_mode = OFF")
        self._loader.execute("PRAGMA synchronous = OFF")
        self._conn: sqlite3.Connection | None = None
        self._deadline: float | None = None
        self._index_count = 0

    def __enter__(self) -> Workspace:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        for conn in (self._loader, self._conn):
            if conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    conn.close()
        self._loader = self._conn = None
        shutil.rmtree(self._dir, ignore_errors=True)

    # -- loading ---------------------------------------------------------

    def add(
        self,
        name: str,
        path: str,
        table: str | None = None,
        encoding: str | None = None,
        delimiter: str | None = None,
    ) -> TableInfo:
        """Register ``path`` under the table name ``name``."""
        if self._loader is None:
            raise RuntimeError("tables must be added before the first query")
        if name in self.tables:
            raise ConfigError(f"table {name!r} is defined twice")
        quote_ident(name)
        check_readable_file(path)
        if is_sqlite(path):
            info = self._add_sqlite(name, path, table)
        else:
            if table is not None:
                raise ConfigError(f"{path}: 'table' only applies to SQLite databases")
            info = self._add_csv(name, path, encoding, delimiter)
        self.tables[name] = info
        return info

    def _add_csv(
        self, name: str, path: str, encoding: str | None, delimiter: str | None
    ) -> TableInfo:
        conn = self._loader
        with open_reader(path, encoding=encoding, delimiter=delimiter) as reader:
            columns = reader.columns
            if len(columns) > MAX_COLUMNS:
                raise InputError(
                    f"{path}: {len(columns)} columns is more than SQLite's limit of {MAX_COLUMNS}"
                )
            column_sql = ", ".join(quote_ident(c) for c in columns)
            conn.execute(f"CREATE TABLE {quote_ident(name)} ({column_sql})")
            placeholders = ", ".join("?" * len(columns))
            insert = f"INSERT INTO {quote_ident(name)} VALUES ({placeholders})"  # nosec B608
            convert = make_converter(self.null_values)
            for chunk in reader.chunks():
                conn.executemany(insert, [[convert(cell) for cell in row] for row in chunk])
            self._keep_zero_padded_columns_as_text(name, columns)
            conn.commit()
            return TableInfo(
                name=name,
                columns=list(columns),
                source=path,
                has_rowid=True,
                rows_loaded=reader.rows,
                short_rows=reader.short_rows,
                long_rows=reader.long_rows,
            )

    def _keep_zero_padded_columns_as_text(self, name: str, columns: list[str]) -> None:
        """If a column holds digit strings with a leading zero, make it all text.

        ``00501`` stays text when loaded, but its neighbour ``10001`` became a
        number. A postcode or ID column must not be half numbers, so the whole
        numbers in such a column are turned back into text (which is lossless,
        because only numbers written the normal way were converted).
        """
        conn = self._loader
        t = quote_ident(name)
        padded = ", ".join(
            f"MAX(typeof({c}) = 'text' AND {c} GLOB '0[0-9]*' AND {c} NOT GLOB '*[^0-9]*')"
            for c in map(quote_ident, columns)
        )
        flags = conn.execute(f"SELECT {padded} FROM {t}").fetchone()  # nosec B608
        for column, flag in zip(columns, flags, strict=True):
            if flag:
                c = quote_ident(column)
                conn.execute(
                    f"UPDATE {t} SET {c} = CAST({c} AS TEXT) "  # nosec B608
                    f"WHERE typeof({c}) = 'integer'"
                )

    def _add_sqlite(self, name: str, path: str, table: str | None) -> TableInfo:
        try:
            probe = sqlite3.connect(sqlite_uri(path), uri=True)
            try:
                actual = resolve_sqlite_table(probe, path, table)
                cursor = probe.execute(f"SELECT * FROM {quote_ident(actual)} LIMIT 0")
                columns = [d[0] for d in cursor.description]
            finally:
                probe.close()
        except sqlite3.Error as exc:
            raise InputError(f"{path}: cannot open SQLite database ({exc})") from None
        alias = f"src{len(self._attached) + 1}"
        self._attached.append((alias, path, actual, name))
        return TableInfo(name=name, columns=columns, source=f"{path}::{actual}", has_rowid=False)

    def index(self, name: str, columns: list[str]) -> None:
        """Create an index on a loaded CSV table (used by key-level diff)."""
        cols = ", ".join(quote_ident(c) for c in columns)
        self._index_count += 1
        index_name = quote_ident(f"rowcheck_idx_{self._index_count}")
        self._loader.execute(f"CREATE INDEX {index_name} ON {quote_ident(name)} ({cols})")
        self._loader.commit()

    # -- querying --------------------------------------------------------

    def connection(self) -> sqlite3.Connection:
        """The read-only, authorizer-guarded connection (opened on first use)."""
        if self._conn is not None:
            return self._conn
        self._loader.close()
        self._loader = None
        conn = sqlite3.connect(sqlite_uri(self._db_path), uri=True)
        for alias, path, actual, name in self._attached:
            conn.execute(f"ATTACH DATABASE ? AS {alias}", (sqlite_uri(path),))
            conn.execute(
                f"CREATE TEMP VIEW {quote_ident(name)} AS "  # nosec B608
                f"SELECT * FROM {alias}.{quote_ident(actual)}"
            )
        conn.create_function("regexp", 2, _regexp, deterministic=True)
        conn.set_authorizer(_authorizer)
        conn.set_progress_handler(self._tick, 20_000)
        self._conn = conn
        return conn

    def _tick(self) -> int:
        return 1 if self._deadline is not None and time.monotonic() > self._deadline else 0

    def query(
        self, sql: str, params: tuple | list = (), timeout: float = 60.0, max_rows: int = 1000
    ) -> tuple[list[str], list[tuple]]:
        """Run one read-only statement; return ``(column names, rows)``.

        Raises :class:`QueryTimeout` after ``timeout`` seconds and never
        returns more than ``max_rows`` rows.
        """
        conn = self.connection()
        self._deadline = time.monotonic() + timeout
        try:
            cursor = conn.execute(sql, params)
            rows = cursor.fetchmany(max_rows)
            names = [d[0] for d in cursor.description] if cursor.description else []
            cursor.close()
            return names, rows
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc):
                raise QueryTimeout(f"stopped after {timeout:g} seconds") from None
            raise
        finally:
            self._deadline = None


_REGEX_CACHE: dict[str, re.Pattern[str]] = {}


def _regexp(pattern: str, value: object) -> bool:
    """SQL ``value REGEXP pattern``: true when the pattern is found in the value."""
    if value is None:
        return False
    compiled = _REGEX_CACHE.get(pattern)
    if compiled is None:
        compiled = _REGEX_CACHE[pattern] = re.compile(pattern)
    return compiled.search(str(value)) is not None


def _authorizer(action: int, arg1: str | None, arg2: str | None, db: str | None, src: str | None):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY
