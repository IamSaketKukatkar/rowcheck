"""Streaming profiler: one pass over the data, bounded memory per column.

Each column starts in *exact* mode: a dictionary of value -> count. While the
column has few different values that dictionary is the whole truth and every
statistic is computed from it at the end. Once a column passes
``EXACT_DISTINCT_CAP`` different values (or its values get too big), the
dictionary is poured into three fixed-size sketches (HyperLogLog, DDSketch and
Misra-Gries) and the column continues in *sketch* mode.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter

from rowcheck import __version__
from rowcheck.reader import Reader, open_reader
from rowcheck.sketches import DDSketch, HeavyHitters, HyperLogLog

EXACT_DISTINCT_CAP = 10_000
EXACT_BYTES_CAP = 4_000_000
TOP_N = 10
MAX_SHOWN_CHARS = 120
QUANTILES = (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)
HISTOGRAM_BINS = 20
DEFAULT_NULL_WORDS = frozenset(
    {"NULL", "null", "Null", "NA", "N/A", "n/a", "NaN", "nan", "None", "none", "#N/A", "\\N"}
)

NUMBER_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
BOOL_WORDS = frozenset({"true", "false", "yes", "no", "t", "f", "y", "n"})
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
NUMERIC_TEXT_RE = re.compile(
    r"[+-]?[$€£₹]? ?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?%?"  # 1,234.50 or 1,00,000
    r"|[+-]?[$€£₹] ?\d+(?:\.\d+)?"  # $12.50
    r"|[+-]?\d+(?:\.\d+)?%"  # 45%
    r"|\(\d+(?:\.\d+)?\)"  # (120) accounting negative
)
_TIME = r"\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
DATE_FORMATS: list[tuple[str, str, re.Pattern[str]]] = [
    ("date", "YYYY-MM-DD", re.compile(r"\d{4}-\d{2}-\d{2}")),
    (
        "datetime",
        "YYYY-MM-DD HH:MM:SS",
        re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}} {_TIME}(?:Z|[+-]\d{{2}}:?\d{{2}})?"),
    ),
    (
        "datetime",
        "YYYY-MM-DDTHH:MM:SS",
        re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}}T{_TIME}(?:Z|[+-]\d{{2}}:?\d{{2}})?"),
    ),
    ("date", "D/M/YYYY or M/D/YYYY", re.compile(r"\d{1,2}/\d{1,2}/\d{4}")),
    (
        "datetime",
        "D/M/YYYY or M/D/YYYY + time",
        re.compile(rf"\d{{1,2}}/\d{{1,2}}/\d{{4}},? {_TIME}(?: ?[AaPp][Mm])?"),
    ),
    ("date", "D-M-YYYY or M-D-YYYY", re.compile(r"\d{1,2}-\d{1,2}-\d{4}")),
    ("date", "D.M.YYYY", re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}")),
    ("date", "YYYY/MM/DD", re.compile(r"\d{4}/\d{1,2}/\d{1,2}")),
    ("date", "D Mon YYYY", re.compile(r"\d{1,2}[- ][A-Za-z]{3,9}[- ]\d{4}")),
    ("date", "Mon D, YYYY", re.compile(r"[A-Za-z]{3,9} \d{1,2},? \d{4}")),
]
ISO_FORMATS = frozenset({"YYYY-MM-DD", "YYYY-MM-DD HH:MM:SS", "YYYY-MM-DDTHH:MM:SS"})


def shorten(value: str, limit: int = MAX_SHOWN_CHARS) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def classify(text: str) -> tuple[str, str | None]:
    """Return ``(kind, date_format)`` for a stripped, non-empty string.

    ``kind`` is one of integer, float, boolean, date, datetime, string.
    """
    first = text[0]
    if (first.isdigit() or first in "+-.") and NUMBER_RE.fullmatch(text):
        return ("integer" if text.lstrip("+-").isdigit() else "float"), None
    if len(text) <= 5 and text.lower() in BOOL_WORDS:
        return "boolean", None
    if 6 <= len(text) <= 40:
        for kind, label, pattern in DATE_FORMATS:
            if pattern.fullmatch(text):
                return kind, label
    return "string", None


class ColumnProfile:
    """Everything we track about one column."""

    def __init__(self, name: str, null_words: frozenset[str] = DEFAULT_NULL_WORDS) -> None:
        self.name = name
        self.null_words = null_words
        self.exact: Counter | None = Counter()
        self._exact_len_checked = 0
        # Filled by _add(), either during the stream (sketch mode) or at the end.
        self.rows = 0
        self.empty = 0
        self.whitespace_only = 0
        self.null_word_counts: Counter = Counter()
        self.padded = 0
        self.kinds: Counter = Counter()
        self.kind_examples: dict[str, list[str]] = {}
        self.date_formats: Counter = Counter()
        self.emails = 0
        self.numeric_text = 0
        self.numeric_text_examples: list[str] = []
        self.leading_zeros = 0
        self.replacement_chars = 0
        self.len_min = math.inf
        self.len_max = 0
        self.len_sum = 0
        self.num_count = 0
        self.num_mean = 0.0
        self.num_m2 = 0.0
        self.num_min = math.inf
        self.num_max = -math.inf
        self.zeros = 0
        self.negatives = 0
        self.non_finite = 0
        self.text_min: str | None = None
        self.text_max: str | None = None
        self.sketch = DDSketch()
        self._exact_numbers: list[tuple[float, int]] = []
        self.hll: HyperLogLog | None = None
        self.heavy: HeavyHitters | None = None

    # -- feeding ---------------------------------------------------------

    def update(self, values: tuple) -> None:
        """Add one chunk of this column's cells."""
        if self.exact is not None:
            self.exact.update(values)
            n = len(self.exact)
            if n > EXACT_DISTINCT_CAP:
                self._spill()
            elif n > 64 and n != self._exact_len_checked:
                self._exact_len_checked = n
                if sum(len(v) for v in self.exact if v) > EXACT_BYTES_CAP:
                    self._spill()
            return
        # Sketch mode: collapse the chunk to its distinct values first, so the
        # expensive per-value work runs once per distinct value in the chunk.
        for value, count in Counter(values).items():
            self._add(value, count, True)
        self.sketch.compact()

    def _spill(self) -> None:
        """Leave exact mode: move the dictionary into the sketches."""
        exact, self.exact = self.exact, None
        self.hll = HyperLogLog()
        self.heavy = HeavyHitters()
        for value, count in exact.items():
            self._add(value, count, True)
        self.sketch.compact()

    def _add(self, value: str | None, count: int, sketching: bool) -> None:
        self.rows += count
        if value is None or value == "":
            self.empty += count
            return
        text = value
        if value[0].isspace() or value[-1].isspace():
            text = value.strip()
            if not text:
                self.whitespace_only += count
                return
            self.padded += count
        if text in self.null_words:
            self.null_word_counts[text] += count
            return
        if sketching:
            self.hll.add(value)
            self.heavy.add(shorten(value), count)
        length = len(value)
        self.len_sum += length * count
        if length < self.len_min:
            self.len_min = length
        if length > self.len_max:
            self.len_max = length
        kind, date_format = classify(text)
        self.kinds[kind] += count
        examples = self.kind_examples.setdefault(kind, [])
        if len(examples) < 3:
            examples.append(shorten(value))
        if kind in ("integer", "float"):
            if kind == "integer" and len(text) > 1 and text.lstrip("+-").startswith("0"):
                self.leading_zeros += count
            x = float(text)
            if not sketching:
                self._exact_numbers.append((x, count))
            self._add_number(x, count)
            return
        if date_format is not None:
            self.date_formats[date_format] += count
            if date_format in ISO_FORMATS:
                if self.text_min is None or text < self.text_min:
                    self.text_min = text
                if self.text_max is None or text > self.text_max:
                    self.text_max = text
            return
        if kind == "string":
            if "@" in text and EMAIL_RE.fullmatch(text):
                self.emails += count
            elif NUMERIC_TEXT_RE.fullmatch(text):
                self.numeric_text += count
                if len(self.numeric_text_examples) < 3:
                    self.numeric_text_examples.append(shorten(value))
            if "�" in text:
                self.replacement_chars += count

    def _add_number(self, x: float, count: int) -> None:
        if math.isinf(x) or math.isnan(x):
            self.non_finite += count
            return
        total = self.num_count + count
        delta = x - self.num_mean
        self.num_mean += delta * count / total
        self.num_m2 += count * delta * (x - self.num_mean)
        self.num_count = total
        if x < self.num_min:
            self.num_min = x
        if x > self.num_max:
            self.num_max = x
        if x == 0:
            self.zeros += count
        elif x < 0:
            self.negatives += count
        self.sketch.add(x, count)

    # -- results ---------------------------------------------------------

    def finish(self) -> dict:
        """Turn the running state into a plain dictionary (JSON-ready)."""
        exact = self.exact
        case_variants: list[list[str]] | None = None
        if exact is not None:
            for value, count in exact.items():
                self._add(value, count, False)
            self.sketch.compact()
            case_variants = _case_variants(exact, self.null_words)
        rows = self.rows
        missing = self.empty + self.whitespace_only + sum(self.null_word_counts.values())
        present = rows - missing
        out: dict = {
            "name": self.name,
            "rows": rows,
            "null_count": self.empty + sum(self.null_word_counts.values()),
            "blank_count": self.whitespace_only,
            "null_rate": _ratio(self.empty + sum(self.null_word_counts.values()), rows),
            "blank_rate": _ratio(self.whitespace_only, rows),
            "null_words": dict(self.null_word_counts.most_common()),
            "present": present,
        }
        if exact is not None:
            real = [
                (v, c)
                for v, c in exact.items()
                if v and v.strip() and v.strip() not in self.null_words
            ]
            out["distinct"] = {"count": len(real), "method": "exact", "exact": True}
            real.sort(key=lambda kv: (-kv[1], kv[0]))
            out["top_values"] = [[shorten(v), c] for v, c in real[:TOP_N]]
            out["top_values_exact"] = True
            out["value_counts"] = {v: c for v, c in real} if len(real) <= 200 and present else None
        else:
            out["distinct"] = {
                "count": self.hll.count(),
                "method": "hyperloglog",
                "exact": False,
                "standard_error": round(self.hll.standard_error, 5),
            }
            out["top_values"] = [[v, c] for v, c in self.heavy.top(TOP_N)]
            out["top_values_exact"] = False
            out["top_values_undercount_at_most"] = self.heavy.error
            out["value_counts"] = None
        out["type"] = self._infer_type(present)
        out["type_counts"] = dict(self.kinds.most_common())
        out["type_examples"] = self.kind_examples
        if present:
            out["length"] = {
                "min": self.len_min,
                "max": self.len_max,
                "mean": round(self.len_sum / present, 2),
            }
        if self.num_count and out["type"].removeprefix("mostly ") in ("integer", "float"):
            out["numeric"] = self._numeric_summary()
        if self.text_min is not None:
            out["date_range"] = {"min": self.text_min, "max": self.text_max}
        patterns: dict = {}
        if self.date_formats:
            patterns["date_formats"] = dict(self.date_formats.most_common())
        if self.emails:
            patterns["email"] = self.emails
        if self.numeric_text:
            patterns["numeric_as_text"] = self.numeric_text
            patterns["numeric_as_text_examples"] = self.numeric_text_examples
        if self.padded:
            patterns["leading_or_trailing_spaces"] = self.padded
        if self.leading_zeros:
            patterns["leading_zeros"] = self.leading_zeros
        if self.replacement_chars:
            patterns["undecodable_characters"] = self.replacement_chars
        if self.non_finite:
            patterns["number_too_large"] = self.non_finite
        if case_variants:
            patterns["mixed_case_duplicates"] = case_variants[:5]
            patterns["mixed_case_duplicate_groups"] = len(case_variants)
        out["patterns"] = patterns
        out["notes"] = self._notes(out)
        return out

    def _infer_type(self, present: int) -> str:
        if not present:
            return "empty"
        k = self.kinds
        numeric = k["integer"] + k["float"]
        dates = k["date"] + k["datetime"]
        for label, hits in (
            ("integer", k["integer"]),
            ("float", numeric),
            ("boolean", k["boolean"]),
            ("date", k["date"]),
            ("datetime", dates if k["datetime"] else 0),
        ):
            if hits == present:
                return label
        for label, hits in (
            ("integer", k["integer"]),
            ("float", numeric),
            ("boolean", k["boolean"]),
            ("date", k["date"]),
            ("datetime", dates if k["datetime"] else 0),
        ):
            if hits >= 0.95 * present:
                return f"mostly {label}"
        return "string"

    def _numeric_summary(self) -> dict:
        n = self.num_count
        sk = self.sketch
        if self.exact is not None:
            quantiles = _exact_quantiles(self._exact_numbers, QUANTILES)
            method, bound = "exact", 0.0
        else:
            quantiles = [sk.quantile(q) for q in QUANTILES]
            if not self.kinds["float"]:
                quantiles = [float(round(v)) for v in quantiles]
            method, bound = "ddsketch", (None if sk.collapsed else sk.alpha)
        summary = {
            "count": n,
            "min": self.num_min,
            "max": self.num_max,
            "mean": self.num_mean,
            "stddev": math.sqrt(self.num_m2 / n) if n else 0.0,
            "zeros": self.zeros,
            "negatives": self.negatives,
            "quantiles": {
                f"p{round(q * 100):02d}": v for q, v in zip(QUANTILES, quantiles, strict=True)
            },
            "quantile_method": method,
            "quantile_relative_error_bound": bound,
        }
        summary["histogram"] = _histogram(sk)
        return summary

    def _notes(self, out: dict) -> list[str]:
        """Plain-English observations worth a human look."""
        notes: list[str] = []
        present = out["present"]
        kinds = self.kinds
        if len(self.date_formats) > 1:
            parts = ", ".join(f"{fmt} ({n:,})" for fmt, n in self.date_formats.most_common())
            notes.append(f"more than one date format in the same column: {parts}")
        base = out["type"].removeprefix("mostly ")
        if out["type"].startswith("mostly "):
            allowed = {
                "integer": {"integer"},
                "float": {"integer", "float"},
                "boolean": {"boolean"},
                "date": {"date"},
                "datetime": {"date", "datetime"},
            }[base]
            for kind, n in kinds.most_common():
                if kind not in allowed:
                    ex = ", ".join(repr(e) for e in self.kind_examples.get(kind, []))
                    notes.append(f"{n:,} values are {kind}, not {base} (for example {ex})")
        if self.padded:
            notes.append(f"{self.padded:,} values have leading or trailing spaces")
        if self.numeric_text:
            ex = ", ".join(repr(e) for e in self.numeric_text_examples)
            notes.append(
                f"{self.numeric_text:,} values look like numbers stored as text (for example {ex})"
            )
        if self.null_word_counts:
            parts = ", ".join(f"{w!r} ({n:,})" for w, n in self.null_word_counts.most_common(3))
            notes.append(f"missing values are written as words: {parts}")
        if self.whitespace_only:
            notes.append(f"{self.whitespace_only:,} values are only spaces")
        groups = out["patterns"].get("mixed_case_duplicate_groups")
        if groups:
            ex = " / ".join(repr(v) for v in out["patterns"]["mixed_case_duplicates"][0])
            notes.append(
                f"{groups:,} values appear in more than one spelling that differs only by "
                f"upper/lower case or spaces (for example {ex})"
            )
        if self.leading_zeros and base in ("integer", "float"):
            notes.append(
                f"{self.leading_zeros:,} whole numbers start with 0 (an ID or postcode "
                "would lose the zero if stored as a number)"
            )
        if self.replacement_chars:
            notes.append(
                f"{self.replacement_chars:,} values contain bytes that are not valid "
                "in the file's encoding"
            )
        if self.non_finite:
            notes.append(
                f"{self.non_finite:,} values read as numbers too large to store "
                "(text such as 1e999 or an ID like 12e3456)"
            )
        if present and out["distinct"]["count"] == 1 and out["rows"] > 1:
            notes.append("every non-missing value is the same")
        return notes


def _ratio(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _exact_quantiles(numbers: list[tuple[float, int]], qs: tuple[float, ...]) -> list[float]:
    """Quantiles from (value, count) pairs: the value at sorted position q * (n - 1)."""
    ordered = sorted(n for n in numbers if math.isfinite(n[0]))
    total = sum(c for _, c in ordered)
    out: list[float] = []
    for q in qs:
        rank = math.floor(q * (total - 1))
        seen = 0
        for value, count in ordered:
            seen += count
            if seen > rank:
                out.append(value)
                break
    return out


def _case_variants(exact: Counter, null_words: frozenset[str]) -> list[list[str]]:
    groups: dict[str, list[str]] = {}
    for value in exact:
        if not value or not value.strip() or value.strip() in null_words:
            continue
        groups.setdefault(value.strip().casefold(), []).append(value)
    found = [sorted(g, key=lambda v: -exact[v]) for g in groups.values() if len(g) > 1]
    found.sort(key=lambda g: -sum(exact[v] for v in g))
    return [[shorten(v, 60) for v in g[:4]] for g in found]


def _histogram(sketch: DDSketch) -> dict | None:
    """Equal-width bins between the 1st and 99th percentile (from the sketch)."""
    lo, hi = sketch.quantile(0.01), sketch.quantile(0.99)
    if lo is None or hi is None or hi <= lo:
        lo, hi = sketch.min, sketch.max
    if hi <= lo:
        return None
    width = (hi - lo) / HISTOGRAM_BINS
    counts = [0.0] * HISTOGRAM_BINS
    below = above = 0.0
    for _key, value, count in sketch.buckets():
        if value < lo:
            below += count
        elif value > hi:
            above += count
        else:
            counts[min(int((value - lo) / width), HISTOGRAM_BINS - 1)] += count
    return {"lo": lo, "hi": hi, "counts": counts, "below": below, "above": above}


class TableProfile:
    """Profile of a whole table: a dictionary plus the live sketches."""

    def __init__(self, data: dict, columns: list[ColumnProfile]) -> None:
        self.data = data
        self.sketches = {c.name: c.sketch for c in columns}

    def column(self, name: str) -> dict | None:
        for col in self.data["columns"]:
            if col["name"] == name:
                return col
        return None


def profile_reader(reader: Reader, null_words: frozenset[str] = DEFAULT_NULL_WORDS) -> TableProfile:
    started = time.perf_counter()
    columns = [ColumnProfile(name, null_words) for name in reader.columns]
    for chunk in reader.chunks():
        for column, values in zip(columns, zip(*chunk, strict=True), strict=True):
            column.update(values)
    finished = [c.finish() for c in columns]
    elapsed = time.perf_counter() - started
    info = reader.info
    data = {
        "rowcheck_version": __version__,
        "source": {
            "path": info.path,
            "kind": info.kind,
            "size_bytes": info.size_bytes,
            "table": info.table,
            "encoding": info.encoding,
            "bom": info.bom,
            "delimiter": info.delimiter,
            "line_endings": info.line_endings,
        },
        "rows": reader.rows,
        "column_count": len(columns),
        "short_rows": reader.short_rows,
        "long_rows": reader.long_rows,
        "blank_lines": reader.blank_lines,
        "ragged_examples": reader.ragged_examples,
        "header_fixes": reader.header_fixes,
        "elapsed_seconds": round(elapsed, 3),
        "rows_per_second": round(reader.rows / elapsed) if elapsed > 0 else None,
        "columns": finished,
    }
    return TableProfile(data, columns)


def profile_path(
    path: str,
    table: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    null_words: frozenset[str] = DEFAULT_NULL_WORDS,
) -> TableProfile:
    with open_reader(path, table=table, encoding=encoding, delimiter=delimiter) as reader:
        return profile_reader(reader, null_words)
