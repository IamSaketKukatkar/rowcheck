"""Turn a profile into a starter rule file for a human to review.

A profile only knows what one snapshot looked like, so every suggestion comes
with a confidence note that says what it is based on.
"""

from __future__ import annotations

import math

from rowcheck import __version__

ACCEPTED_VALUES_MAX = 25


def toml_string(value: str) -> str:
    """A TOML basic string literal for any Python string."""
    out = ['"']
    for ch in value:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif code < 0x20 or code == 0x7F:
            out.append(f"\\u{code:04x}")
        elif 0xD800 <= code <= 0xDFFF:
            out.append("\\ufffd")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _toml_number(value: float) -> str:
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def _block(rule_type: str, confidence: str, why: str, lines: list[str]) -> str:
    head = [f"# confidence: {confidence}. {why}", "[[rules]]", f'type = "{rule_type}"']
    return "\n".join(head + lines) + "\n"


def suggest_rules(profile: dict, table: str = "data") -> str:
    """Return the text of a TOML rule file."""
    rows = profile["rows"]
    source = profile["source"]["path"]
    out = [
        f"# Starter rules suggested by rowcheck {__version__} from a profile of:",
        f"#   {source}  ({rows:,} rows, {profile['column_count']} columns)",
        "#",
        "# These rules describe what THIS snapshot looked like. They are guesses, not facts",
        "# about your data. Read each one, delete what is wrong, tighten what is loose.",
        "",
        f"default_table = {toml_string(table)}",
        "",
    ]
    if rows:
        low, high = max(1, math.floor(rows * 0.5)), math.ceil(rows * 2)
        out.append(
            _block(
                "row_count",
                "low",
                f"This snapshot has {rows:,} rows; the bounds are simply half and double.",
                [f"min = {low}", f"max = {high}"],
            )
        )
    for col in profile["columns"]:
        out.extend(_column_rules(col, rows))
    return "\n".join(out).rstrip("\n") + "\n"


def _column_rules(col: dict, rows: int) -> list[str]:
    blocks: list[str] = []
    name = toml_string(col["name"])
    present = col["present"]
    if not present:
        return blocks
    missing = rows - present
    size_note = "" if rows >= 1000 else f" Only {rows:,} rows, so this is weak evidence."
    if missing == 0:
        blocks.append(
            _block(
                "not_null",
                "high" if rows >= 1000 else "medium",
                f"0 of {rows:,} rows were missing.{size_note}",
                [f"column = {name}"],
            )
        )
    distinct = col["distinct"]
    if distinct["exact"] and distinct["count"] == present and present > 1 and missing == 0:
        blocks.append(
            _block(
                "unique",
                "high" if rows >= 1000 else "medium",
                f"All {present:,} values were different (counted exactly).{size_note}",
                [f"column = {name}"],
            )
        )
    elif not distinct["exact"] and distinct["count"] >= 0.98 * present and missing == 0:
        blocks.append(
            _block(
                "unique",
                "low",
                f"About {distinct['count']:,} different values in {present:,} rows. That count "
                f"is an estimate (typical error {distinct['standard_error']:.1%}), so this "
                "column may or may not be a key. Run the rule to find out.",
                [f"column = {name}"],
            )
        )
    base = col["type"]
    if base in ("integer", "float", "date", "datetime"):
        wanted = {"integer": "integer", "float": "number"}.get(base, base)
        iso_only = set(col["patterns"].get("date_formats", {})) <= {
            "YYYY-MM-DD",
            "YYYY-MM-DD HH:MM:SS",
            "YYYY-MM-DDTHH:MM:SS",
        }
        leading_zero = col["patterns"].get("leading_zeros", 0)
        if base in ("date", "datetime") and not iso_only:
            pass  # the SQL date check only understands ISO dates
        elif leading_zero:
            pass  # 007 is loaded as text on purpose
        else:
            blocks.append(
                _block(
                    "type",
                    "high" if rows >= 1000 else "medium",
                    f"All {present:,} non-missing values were {base}.{size_note}",
                    [f"column = {name}", f'is = "{wanted}"'],
                )
            )
    values = col.get("value_counts")
    numeric = col.get("numeric")
    if (
        values is not None
        and 1 <= len(values) <= ACCEPTED_VALUES_MAX
        and base in ("string", "boolean", "integer")
        and present >= 20 * len(values)
    ):
        listed = ", ".join(_toml_value(v, base) for v in sorted(values))
        blocks.append(
            _block(
                "accepted_values",
                "medium",
                f"Only {len(values)} different values in {present:,} rows. A value that is "
                "valid but rare may simply be missing from this snapshot.",
                [f"column = {name}", f"values = [{listed}]"],
            )
        )
    elif numeric and base in ("integer", "float") and not col["patterns"].get("leading_zeros"):
        lo, hi = numeric["min"], numeric["max"]
        blocks.append(
            _block(
                "range",
                "low",
                f"Smallest value seen was {_toml_number(lo)} and largest {_toml_number(hi)}. "
                "Replace these with the limits that make sense for the real thing.",
                [f"column = {name}", f"min = {_toml_number(lo)}", f"max = {_toml_number(hi)}"],
            )
        )
    if col["patterns"].get("email", 0) == present:
        blocks.append(
            _block(
                "regex",
                "medium",
                f"All {present:,} values looked like e-mail addresses.",
                [f"column = {name}", 'pattern = "^[^@\\\\s]+@[^@\\\\s]+\\\\.[^@\\\\s]+$"'],
            )
        )
    return blocks


def _toml_value(value: str, base: str) -> str:
    if base == "integer":
        try:
            if str(int(value)) == value:
                return value
        except ValueError:
            pass
    return toml_string(value)
