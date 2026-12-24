"""The one place where SQL text is put together.

Security scanners rightly flag any SQL built with string formatting, because
that is how SQL injection happens. rowcheck has to build SQL (the table and
column names come from the user's files), so the building is kept in this
small module and follows two rules that the rest of the code relies on:

* every table or column name that reaches these functions has been through
  :func:`rowcheck.reader.quote_ident` (wrapped in double quotes, inner quotes
  doubled), or is a fixed piece of SQL written in this code base;
* values never reach these functions at all: they are passed separately as
  bound parameters (``?``).

The only SQL that is not built here is a hand-written ``sql`` rule, which is
run as given on a connection that can do nothing but read.
"""

from __future__ import annotations


def select(columns: str, source: str, where: str = "", tail: str = "") -> str:
    """``SELECT columns FROM source [WHERE where] [tail]`` on separate lines."""
    sql = f"SELECT {columns}\nFROM {source}"  # nosec B608 - quoted names only, see module docstring
    if where:
        sql += f"\nWHERE {where}"
    if tail:
        sql += f"\n{tail}"
    return sql


def subquery(sql: str) -> str:
    """Indent a query and wrap it in brackets, to use it as a FROM source."""
    body = "\n".join("  " + line for line in sql.splitlines())
    return f"(\n{body}\n)"


def count_of(sql: str) -> str:
    """Count the rows a query returns, without changing the query itself."""
    return select("COUNT(*)", f"(\n{sql}\n)")


def first_rows(sql: str) -> str:
    """The first rows of a query; the limit is a bound parameter."""
    return select("*", f"(\n{sql}\n)", tail="LIMIT ?")


def insert_row(table: str, width: int) -> str:
    """``INSERT`` with one bound parameter per column."""
    marks = ", ".join("?" * width)
    return f"INSERT INTO {table} VALUES ({marks})"  # nosec B608 - quoted name, bound values


def integers_to_text(table: str, column: str) -> str:
    """Turn the whole numbers of one column back into text."""
    return (
        f"UPDATE {table} SET {column} = CAST({column} AS TEXT) "  # nosec B608 - quoted names
        f"WHERE typeof({column}) = 'integer'"
    )


def view_of(name: str, source: str) -> str:
    """A temporary view that gives an attached table a plain name."""
    return f"CREATE TEMP VIEW {name} AS SELECT * FROM {source}"  # nosec B608 - quoted names
