"""Render results as terminal text, Markdown, JUnit XML and HTML.

Every value that came from the data is escaped for the format it goes into.
The HTML page is one self-contained file: no scripts, no external links, and
a Content-Security-Policy that only allows its own style block (by hash).
"""

from __future__ import annotations

import base64
import hashlib
import html
import re
import xml.etree.ElementTree as ET  # nosec B405 - only used to build XML, never to parse it

from rowcheck import __version__
from rowcheck.check import RuleResult
from rowcheck.diff import THRESHOLD_NOTES

STYLE = """
body{font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;color:#1b1f24;
background:#f6f7f9}
main{max-width:1100px;margin:0 auto;padding:16px}
h1{font-size:22px;margin:8px 0}h2{font-size:18px;margin:24px 0 8px}h3{font-size:15px;margin:0 0 6px}
.tw{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:#fff}
td,th{border:1px solid #d9dde3;padding:4px 8px;text-align:left;vertical-align:top;
overflow-wrap:anywhere}
th{background:#eef0f3}
pre{background:#fff;border:1px solid #d9dde3;padding:8px;overflow-x:auto;white-space:pre-wrap;
overflow-wrap:anywhere;font-size:13px}
.card{background:#fff;border:1px solid #d9dde3;border-radius:6px;padding:10px 12px;margin:10px 0}
.pass,.stable{color:#1a7f37;font-weight:600}.fail,.error,.major{color:#b42318;font-weight:600}
.warn,.moderate{color:#9a6700;font-weight:600}
.muted{color:#57606a}.num{text-align:right;white-space:nowrap}
svg{max-width:100%;height:auto}
ul{margin:4px 0;padding-left:20px}
"""
_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_num(value: object) -> str:
    """Numbers the way a person reads them."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        if value.is_integer() and abs(value) < 1e15:
            return f"{int(value):,}"
        return f"{value:,.4g}" if abs(value) < 1e6 else f"{value:,.2f}"
    return str(value)


def fmt_bytes(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{n} bytes"


def fmt_pct(rate: float) -> str:
    if rate == 0:
        return "0%"
    return f"{rate:.2%}" if rate >= 0.0001 else "<0.01%"


def cell_text(value: object, limit: int = 80) -> str:
    """A data value on one line, with control characters made visible."""
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return f"<blob {len(value)} bytes>"
    text = str(value)
    text = "".join(ch if ch.isprintable() else repr(ch)[1:-1] for ch in text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def md_cell(value: object, limit: int = 80) -> str:
    text = cell_text(value, limit)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for ch in "\\|`*_[]":
        text = text.replace(ch, "\\" + ch)
    return text


def html_page(title: str, body: str) -> str:
    digest = base64.b64encode(hashlib.sha256(STYLE.encode("utf-8")).digest()).decode("ascii")
    csp = (
        f"default-src 'none'; style-src 'sha256-{digest}'; img-src data:; "
        "base-uri 'none'; form-action 'none'"
    )
    return (
        "<!doctype html>\n<html lang=en>\n<head>\n<meta charset=utf-8>\n"
        f'<meta http-equiv="Content-Security-Policy" content="{esc(csp)}">\n'
        '<meta name=viewport content="width=device-width,initial-scale=1">\n'
        '<meta name=referrer content="no-referrer">\n'
        f"<title>{esc(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"{body}\n<p class=muted>Made by rowcheck {esc(__version__)}.</p>\n"
        "</main>\n</body>\n</html>\n"
    )


def html_table(headers: list[str], rows: list[list[str]], raw: bool = False) -> str:
    """A scrollable table. Cells are escaped unless ``raw`` (already-safe HTML)."""
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    lines = [f"<div class=tw><table>\n<tr>{head}</tr>"]
    for row in rows:
        cells = "".join(f"<td>{c if raw else esc(c)}</td>" for c in row)
        lines.append(f"<tr>{cells}</tr>")
    lines.append("</table></div>")
    return "\n".join(lines)


def svg_bars(counts: list[float], label: str, width: int = 260, height: int = 60) -> str:
    """A tiny bar chart as inline SVG (no styles, no scripts)."""
    if not counts or max(counts) <= 0:
        return ""
    top = max(counts)
    step = width / len(counts)
    bars = []
    for i, c in enumerate(counts):
        h = round((height - 2) * c / top, 2)
        bars.append(
            f'<rect x="{i * step + 0.5:.2f}" y="{height - h:.2f}" '
            f'width="{max(step - 1, 1):.2f}" height="{h:.2f}" fill="#4a6fa5"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{esc(label)}">'
        f'<rect width="{width}" height="{height}" fill="#f6f7f9"/>{"".join(bars)}</svg>'
    )


# -- profile -------------------------------------------------------------


def _source_line(data: dict) -> str:
    src = data["source"]
    bits = [
        f"{data['rows']:,} rows",
        f"{data['column_count']} columns",
        fmt_bytes(src["size_bytes"]),
    ]
    if src["kind"] == "csv":
        delim = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}.get(
            src["delimiter"], repr(src["delimiter"])
        )
        bits += [src["encoding"], f"{delim}-separated", f"line ends {src['line_endings']}"]
    else:
        bits.append(f"SQLite table {src['table']}")
    return ", ".join(bits)


def _file_notes(data: dict) -> list[str]:
    notes = []
    if data["short_rows"] or data["long_rows"]:
        where = ", ".join(
            f"line {e['line']} has {e['fields']} fields" for e in data["ragged_examples"][:3]
        )
        notes.append(
            f"ragged rows: {data['short_rows']:,} with too few fields (padded with empty "
            f"cells), {data['long_rows']:,} with too many (extra cells dropped); "
            f"expected {data['column_count']} fields; {where}"
        )
    if data["blank_lines"]:
        notes.append(f"{data['blank_lines']:,} blank lines skipped")
    notes.extend(data["header_fixes"])
    return notes


def _distinct_text(col: dict) -> str:
    d = col["distinct"]
    if d["exact"]:
        return f"{d['count']:,} (exact)"
    return f"~{d['count']:,} (HyperLogLog, typical error {d['standard_error']:.1%})"


def _numeric_line(col: dict) -> str | None:
    n = col.get("numeric")
    if not n:
        return None
    q = n["quantiles"]
    approx = "" if n["quantile_method"] == "exact" else " (quantiles approximate, within 1%)"
    return (
        f"min {fmt_num(n['min'])}  p01 {fmt_num(q['p01'])}  p25 {fmt_num(q['p25'])}  "
        f"p50 {fmt_num(q['p50'])}  p75 {fmt_num(q['p75'])}  p99 {fmt_num(q['p99'])}  "
        f"max {fmt_num(n['max'])}  mean {fmt_num(n['mean'])}  stddev {fmt_num(n['stddev'])}"
        f"{approx}"
    )


def _top_text(col: dict, limit: int = 5) -> str | None:
    top = col["top_values"][:limit]
    if not top or top[0][1] < max(2, 0.001 * col["present"]):
        return None  # nothing repeats often enough to be worth listing
    mark = "" if col["top_values_exact"] else " (counts are lower bounds)"
    return ", ".join(f"{cell_text(v, 40)!r} x{c:,}" for v, c in top) + mark


def profile_text(data: dict) -> str:
    lines = [f"{data['source']['path']}", f"  {_source_line(data)}"]
    for note in _file_notes(data):
        lines.append(f"  ! {note}")
    lines.append("")
    for i, col in enumerate(data["columns"], start=1):
        lines.append(
            f"[{i}] {cell_text(col['name'], 60)}  {col['type']}  "
            f"missing {fmt_pct(col['null_rate'])}  blank {fmt_pct(col['blank_rate'])}  "
            f"distinct {_distinct_text(col)}"
        )
        numeric = _numeric_line(col)
        if numeric:
            lines.append(f"    {numeric}")
        if "date_range" in col:
            lines.append(f"    from {col['date_range']['min']} to {col['date_range']['max']}")
        if "length" in col and not numeric and "date_range" not in col:
            ln = col["length"]
            lines.append(f"    length {ln['min']} to {ln['max']} characters (mean {ln['mean']})")
        top = _top_text(col)
        if top:
            lines.append(f"    top: {top}")
        for note in col["notes"]:
            lines.append(f"    ! {note}")
    seconds = data["elapsed_seconds"]
    lines.append("")
    lines.append(
        f"profiled in {seconds:.1f} s ({fmt_num(data['rows_per_second'])} rows per second)"
    )
    return "\n".join(lines) + "\n"


def profile_markdown(data: dict) -> str:
    lines = [
        f"# Profile of `{md_cell(data['source']['path'], 200)}`",
        "",
        md_cell(_source_line(data), 400),
        "",
    ]
    for note in _file_notes(data):
        lines.append(f"- {md_cell(note, 400)}")
    lines += [
        "",
        "| # | column | type | missing | distinct | min | median | max | notes |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for i, col in enumerate(data["columns"], start=1):
        n = col.get("numeric")
        dr = col.get("date_range")
        lo = fmt_num(n["min"]) if n else (dr["min"] if dr else "")
        hi = fmt_num(n["max"]) if n else (dr["max"] if dr else "")
        mid = fmt_num(n["quantiles"]["p50"]) if n else ""
        notes = "; ".join(col["notes"])
        lines.append(
            f"| {i} | {md_cell(col['name'])} | {col['type']} | {fmt_pct(col['null_rate'])} | "
            f"{md_cell(_distinct_text(col))} | {md_cell(lo)} | {md_cell(mid)} | {md_cell(hi)} | "
            f"{md_cell(notes, 300)} |"
        )
    return "\n".join(lines) + "\n"


def profile_html(data: dict) -> str:
    parts = [
        f"<h1>Profile of {esc(data['source']['path'])}</h1>",
        f"<p>{esc(_source_line(data))}</p>",
    ]
    notes = _file_notes(data)
    if notes:
        parts.append("<ul>" + "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ul>")
    rows = []
    for i, col in enumerate(data["columns"], start=1):
        rows.append(
            [
                str(i),
                cell_text(col["name"]),
                col["type"],
                fmt_pct(col["null_rate"]),
                _distinct_text(col),
                "; ".join(col["notes"]),
            ]
        )
    parts.append(html_table(["#", "column", "type", "missing", "distinct", "notes"], rows))
    parts.append("<h2>Columns</h2>")
    for col in data["columns"]:
        card = [f"<div class=card><h3>{esc(cell_text(col['name']))} "]
        card.append(f"<span class=muted>{esc(col['type'])}</span></h3>")
        numeric = _numeric_line(col)
        if numeric:
            card.append(f"<p>{esc(numeric)}</p>")
            hist = col["numeric"].get("histogram")
            if hist:
                label = (
                    f"histogram of {col['name']} from {fmt_num(hist['lo'])} "
                    f"to {fmt_num(hist['hi'])}"
                )
                card.append(svg_bars(hist["counts"], label))
                card.append(
                    f"<p class=muted>Histogram from {esc(fmt_num(hist['lo']))} to "
                    f"{esc(fmt_num(hist['hi']))} (1st to 99th percentile), 20 equal bins.</p>"
                )
        elif _top_text(col):
            counts = [float(c) for _v, c in col["top_values"]]
            card.append(svg_bars(counts, f"top values of {col['name']}", width=160))
        if "date_range" in col:
            card.append(
                f"<p>from {esc(col['date_range']['min'])} to {esc(col['date_range']['max'])}</p>"
            )
        top = _top_text(col, 10)
        if top:
            card.append(f"<p>Top values: {esc(top)}</p>")
        if col["notes"]:
            card.append("<ul>" + "".join(f"<li>{esc(n)}</li>" for n in col["notes"]) + "</ul>")
        card.append("</div>")
        parts.append("".join(card))
    return html_page(f"rowcheck profile: {data['source']['path']}", "\n".join(parts))


# -- check ---------------------------------------------------------------


def summarise(results: list[RuleResult]) -> dict:
    counts = {"pass": 0, "fail": 0, "warn": 0, "error": 0}
    for r in results:
        counts[r.status] += 1
    counts["total"] = len(results)
    return counts


def _summary_line(results: list[RuleResult]) -> str:
    c = summarise(results)
    verdict = "FAILED" if c["fail"] or c["error"] else "PASSED"
    return (
        f"{verdict}: {c['total']} rules, {c['pass']} passed, {c['fail']} failed, "
        f"{c['warn']} warnings, {c['error']} could not run"
    )


def _sample_lines(r: RuleResult, indent: str = "      ") -> list[str]:
    """A few failing rows as text: the row number and the columns the rule is about."""
    if not r.sample_rows:
        return []
    keep = list(range(len(r.sample_columns)))
    if r.focus:
        wanted = set(r.focus) | {"_row", "_copies", "_copy"}
        keep = [i for i, c in enumerate(r.sample_columns) if c in wanted] or keep
    lines = [indent + " | ".join(cell_text(r.sample_columns[i], 28) for i in keep)]
    for row in r.sample_rows:
        lines.append(indent + " | ".join(cell_text(row[i], 28) for i in keep))
    return lines


def check_text(results: list[RuleResult], show_sql: bool = False) -> str:
    lines = []
    for r in results:
        lines.append(f"{r.status.upper():5}  {cell_text(r.name, 70)}  [{r.type}]  {r.message}")
        if show_sql and r.sql:
            lines.extend("         " + s for s in r.sql.splitlines())
            if r.params:
                lines.append(f"         -- parameters: {r.params!r}")
        if r.status in ("fail", "warn"):
            lines.extend(_sample_lines(r))
    lines.append("")
    lines.append(_summary_line(results))
    return "\n".join(lines) + "\n"


def check_markdown(results: list[RuleResult]) -> str:
    lines = [
        "# rowcheck report",
        "",
        f"**{_summary_line(results)}**",
        "",
        "| status | rule | type | table | failing rows | detail |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.status} | {md_cell(r.name)} | {r.type} | {md_cell(r.table)} | "
            f"{r.failing:,} | {md_cell(r.message, 200)} |"
        )
    for r in results:
        if r.status == "pass":
            continue
        lines += ["", f"## {r.status}: {md_cell(r.name)}", "", md_cell(r.message, 400), ""]
        if r.sql:
            fence = "````" if "```" in r.sql else "```"
            lines += [f"{fence}sql", r.sql, fence]
            if r.params:
                lines.append(f"Parameters: `{md_cell(repr(r.params), 300)}`")
        if r.sample_rows:
            lines += ["", "| " + " | ".join(md_cell(c, 30) for c in r.sample_columns) + " |"]
            lines.append("|" + "---|" * len(r.sample_columns))
            for row in r.sample_rows:
                lines.append("| " + " | ".join(md_cell(v, 30) for v in row) + " |")
    return "\n".join(lines) + "\n"


def _xml_text(text: str) -> str:
    return _XML_BAD.sub("?", text)


def check_junit(results: list[RuleResult]) -> str:
    c = summarise(results)
    suite = ET.Element(
        "testsuite",
        name="rowcheck",
        tests=str(c["total"]),
        failures=str(c["fail"]),
        errors=str(c["error"]),
        skipped="0",
        time=f"{sum(r.elapsed_ms for r in results) / 1000:.3f}",
    )
    for r in results:
        case = ET.SubElement(
            suite,
            "testcase",
            classname=_xml_text(f"rowcheck.{r.table}"),
            name=_xml_text(r.name),
            time=f"{r.elapsed_ms / 1000:.3f}",
        )
        body = "\n".join([r.sql, f"parameters: {r.params!r}", *_sample_lines(r, "")])
        if r.status == "fail":
            node = ET.SubElement(case, "failure", message=_xml_text(r.message), type=r.type)
            node.text = _xml_text(body)
        elif r.status == "error":
            node = ET.SubElement(case, "error", message=_xml_text(r.message), type=r.type)
            node.text = _xml_text(body)
        elif r.status == "warn":
            node = ET.SubElement(case, "system-out")
            node.text = _xml_text(f"warning: {r.message}\n{body}")
    root = ET.Element("testsuites")
    root.append(suite)
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def check_html(results: list[RuleResult], title: str = "rowcheck report") -> str:
    c = summarise(results)
    verdict = "fail" if c["fail"] or c["error"] else "pass"
    parts = [
        f"<h1>{esc(title)}</h1>",
        f"<p class={verdict}>{esc(_summary_line(results))}</p>",
    ]
    rows = []
    for r in results:
        rows.append(
            [
                f"<span class={esc(r.status)}>{esc(r.status)}</span>",
                esc(cell_text(r.name)),
                esc(r.type),
                esc(cell_text(r.table)),
                f"{r.failing:,}",
                esc(r.message),
            ]
        )
    parts.append(
        html_table(["status", "rule", "type", "table", "failing rows", "detail"], rows, raw=True)
    )
    for r in results:
        if r.status == "pass":
            continue
        parts.append(f"<h2><span class={esc(r.status)}>{esc(r.status)}</span>: {esc(r.name)}</h2>")
        if r.description:
            parts.append(f"<p>{esc(r.description)}</p>")
        parts.append(f"<p>{esc(r.message)}</p>")
        if r.sql:
            parts.append(f"<pre>{esc(r.sql)}</pre>")
            if r.params:
                parts.append(f"<p class=muted>Parameters: {esc(repr(r.params))}</p>")
        if r.sample_rows:
            parts.append(
                html_table(
                    [cell_text(c, 40) for c in r.sample_columns],
                    [[cell_text(v, 60) for v in row] for row in r.sample_rows],
                )
            )
    return html_page(title, "\n".join(parts))


# -- diff ----------------------------------------------------------------


def _drift_cells(col: dict) -> tuple[str, str]:
    d = col.get("drift")
    if not d:
        return "-", "-"
    test = "KS D" if d["test"] == "kolmogorov-smirnov" else "chi2"
    p = d["p_value"]
    p_text = "<0.001" if p < 0.001 else f"{p:.3f}"
    return f"{d['psi']:.3f}", f"{test} {fmt_num(float(d['statistic']))} (p {p_text})"


def _schema_lines(diff: dict) -> list[str]:
    s = diff["schema"]
    lines = []
    if s["added"]:
        lines.append("columns added: " + ", ".join(s["added"]))
    if s["removed"]:
        lines.append("columns removed: " + ", ".join(s["removed"]))
    for change in s["type_changes"]:
        lines.append(f"type of {change['column']} changed: {change['old']} -> {change['new']}")
    if s["reordered"]:
        lines.append("the shared columns are in a different order")
    return lines or ["no schema changes"]


def _rows_line(diff: dict) -> str:
    pct = diff["row_change_pct"]
    pct_text = f" ({pct:+.2f}%)" if pct is not None else ""
    return (
        f"rows: {diff['old']['rows']:,} -> {diff['new']['rows']:,} "
        f"({diff['row_change']:+,}){pct_text}"
    )


def _key_lines(k: dict) -> list[str]:
    lines = [
        f"key: {', '.join(k['key'])}",
        f"rows added: {k['added']:,}   rows removed: {k['removed']:,}   "
        f"rows changed: {k['changed']:,}",
    ]
    if k["duplicate_keys_old"] or k["duplicate_keys_new"]:
        lines.append(
            f"warning: the key is not unique ({k['duplicate_keys_old']:,} repeated key values "
            f"in old, {k['duplicate_keys_new']:,} in new), so the counts above are inflated"
        )
    for column, n in sorted(k["changed_by_column"].items(), key=lambda kv: -kv[1])[:10]:
        lines.append(f"  changed in {column}: {n:,} rows")
    for item in k["changed_sample"]:
        key = ", ".join(cell_text(v, 30) for v in item["key"])
        changes = "; ".join(
            f"{c}: {cell_text(a, 30)} -> {cell_text(b, 30)}"
            for c, (a, b) in list(item["changes"].items())[:4]
        )
        lines.append(f"  e.g. [{key}] {changes}")
    for label in ("added", "removed"):
        for row in k[f"{label}_sample"][:3]:
            lines.append(f"  e.g. {label} key [{', '.join(cell_text(v, 30) for v in row)}]")
    return lines


def diff_text(diff: dict) -> str:
    lines = [
        f"old: {diff['old']['path']}",
        f"new: {diff['new']['path']}",
        _rows_line(diff),
        "",
        "Schema",
    ]
    lines += ["  " + s for s in _schema_lines(diff)]
    lines += ["", "Columns (worst first)"]
    ordered = sorted(
        diff["columns"],
        key=lambda c: (
            -{"stable": 0, "moderate": 1, "major": 2}[c["verdict"]],
            -(c.get("drift") or {}).get("psi", 0.0),
        ),
    )
    for col in ordered:
        psi_text, test_text = _drift_cells(col)
        lines.append(
            f"  {col['verdict'].upper():8} {cell_text(col['name'], 40)}  "
            f"PSI {psi_text}  {test_text}"
        )
        for reason in col["reasons"]:
            lines.append(f"           {reason}")
    if diff["key_diff"]:
        lines += ["", "Rows by key"]
        lines += ["  " + s for s in _key_lines(diff["key_diff"])]
    lines += ["", "How to read this"]
    lines += ["  - " + n for n in THRESHOLD_NOTES]
    return "\n".join(lines) + "\n"


def _diff_rows(diff: dict) -> list[list[str]]:
    rows = []
    for col in diff["columns"]:
        psi_text, test_text = _drift_cells(col)
        rows.append(
            [
                col["verdict"],
                cell_text(col["name"], 60),
                col["type_new"],
                f"{fmt_pct(col['null_rate_old'])} -> {fmt_pct(col['null_rate_new'])}",
                f"{col['distinct_old']:,} -> {col['distinct_new']:,}",
                psi_text,
                test_text,
                "; ".join(col["reasons"]),
            ]
        )
    return rows


DIFF_HEADERS = ["verdict", "column", "type", "missing", "distinct", "PSI", "test", "why"]


def diff_markdown(diff: dict) -> str:
    lines = [
        "# rowcheck diff",
        "",
        f"- old: `{md_cell(diff['old']['path'], 200)}`",
        f"- new: `{md_cell(diff['new']['path'], 200)}`",
        f"- {_rows_line(diff)}",
        "",
        "## Schema",
        "",
    ]
    lines += [f"- {md_cell(s, 300)}" for s in _schema_lines(diff)]
    lines += ["", "## Columns", "", "| " + " | ".join(DIFF_HEADERS) + " |"]
    lines.append("|" + "---|" * len(DIFF_HEADERS))
    for row in _diff_rows(diff):
        lines.append("| " + " | ".join(md_cell(c, 300) for c in row) + " |")
    if diff["key_diff"]:
        lines += ["", "## Rows by key", ""]
        lines += [f"- {md_cell(s, 300)}" for s in _key_lines(diff["key_diff"])]
    lines += ["", "## How to read this", ""]
    lines += [f"- {n}" for n in THRESHOLD_NOTES]
    return "\n".join(lines) + "\n"


def diff_html(diff: dict) -> str:
    parts = [
        "<h1>rowcheck diff</h1>",
        f"<p>old: {esc(diff['old']['path'])}<br>new: {esc(diff['new']['path'])}<br>"
        f"{esc(_rows_line(diff))}</p>",
        "<h2>Schema</h2>",
        "<ul>" + "".join(f"<li>{esc(s)}</li>" for s in _schema_lines(diff)) + "</ul>",
        "<h2>Columns</h2>",
    ]
    rows = []
    for row in _diff_rows(diff):
        verdict = row[0]
        rows.append(
            [f"<span class={esc(verdict)}>{esc(verdict)}</span>"] + [esc(c) for c in row[1:]]
        )
    parts.append(html_table(DIFF_HEADERS, rows, raw=True))
    if diff["key_diff"]:
        parts.append("<h2>Rows by key</h2>")
        parts.append(
            "<ul>" + "".join(f"<li>{esc(s)}</li>" for s in _key_lines(diff["key_diff"])) + "</ul>"
        )
    parts.append("<h2>How to read this</h2>")
    parts.append("<ul>" + "".join(f"<li>{esc(n)}</li>" for n in THRESHOLD_NOTES) + "</ul>")
    return html_page("rowcheck diff", "\n".join(parts))
