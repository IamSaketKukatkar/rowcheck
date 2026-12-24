"""Command line: ``rowcheck profile | suggest | check | diff``."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
from datetime import UTC, datetime

from rowcheck import __version__, report
from rowcheck.check import exit_status, export_failures, run_rules
from rowcheck.csvsafe import rows_to_csv
from rowcheck.diff import diff_profiles, key_diff
from rowcheck.errors import ConfigError, RowcheckError
from rowcheck.profile import DEFAULT_NULL_WORDS, profile_path
from rowcheck.rules import load_rule_file
from rowcheck.store import Workspace
from rowcheck.suggest import suggest_rules

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130
DELIMITER_NAMES = {"tab": "\t", "\\t": "\t", "comma": ",", "semicolon": ";", "pipe": "|"}


class UsageError(ConfigError):
    """A bad combination of command line values."""


def positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not value > 0 or value != value or value == float("inf"):
        raise argparse.ArgumentTypeError("must be a number greater than 0")
    return value


def whole_number(minimum: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be {minimum} or more")
        return value

    return parse


def delimiter(text: str) -> str:
    value = DELIMITER_NAMES.get(text.lower(), text)
    if len(value) != 1:
        raise argparse.ArgumentTypeError(
            "must be one character, or one of: tab, comma, semicolon, pipe"
        )
    return value


def moment(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "must look like 2026-12-24 or 2026-12-24T10:30:00"
        ) from None
    return value.astimezone(UTC) if value.tzinfo else value


def _add_csv_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--table", help="table to read when the file is a SQLite database")
    p.add_argument("--encoding", help="text encoding of a CSV file (default: detect)")
    p.add_argument("--delimiter", type=delimiter, help="CSV delimiter (default: detect)")


def _add_report_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.add_argument("--html", metavar="PATH", help="also write an HTML report ('-' for stdout)")
    p.add_argument("--md", metavar="PATH", help="also write a Markdown report ('-' for stdout)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rowcheck",
        description="Data quality checks for CSV files and SQLite databases.",
    )
    parser.add_argument("--version", action="version", version=f"rowcheck {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("profile", help="describe every column of a file or table")
    p.add_argument("data", help="CSV file or SQLite database")
    _add_csv_options(p)
    p.add_argument(
        "--null",
        action="append",
        default=[],
        metavar="WORD",
        help="also treat this word as missing (can be repeated)",
    )
    _add_report_options(p)

    p = sub.add_parser("suggest", help="write a starter rule file from a profile")
    p.add_argument("data", help="CSV file or SQLite database")
    _add_csv_options(p)
    p.add_argument("--name", default="data", help="table name to use in the rule file")
    p.add_argument("--out", default="-", metavar="PATH", help="where to write the rules")

    p = sub.add_parser("check", help="run the rules; exit 1 if any rule fails")
    p.add_argument("data", nargs="?", help="CSV file or SQLite database for the default table")
    p.add_argument("--rules", required=True, metavar="FILE", help="rule file (TOML)")
    _add_csv_options(p)
    p.add_argument(
        "--ref",
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="another table the rules mention (can be repeated)",
    )
    p.add_argument("--sample", type=whole_number(0), default=5, help="failing rows to show (5)")
    p.add_argument(
        "--timeout", type=positive_float, default=60.0, help="seconds allowed per query (60)"
    )
    p.add_argument("--now", type=moment, help="pretend this is the current time (freshness)")
    p.add_argument("--show-sql", action="store_true", help="print the SQL of every rule")
    p.add_argument("--junit", metavar="PATH", help="also write JUnit XML ('-' for stdout)")
    p.add_argument("--failed-rows", metavar="DIR", help="write failing rows of each rule as CSV")
    p.add_argument(
        "--max-failed-rows",
        type=whole_number(1),
        default=1000,
        help="most rows per exported CSV (1000)",
    )
    _add_report_options(p)

    p = sub.add_parser("diff", help="compare two snapshots of the same table")
    p.add_argument("old", help="older CSV file or SQLite database")
    p.add_argument("new", help="newer CSV file or SQLite database")
    _add_csv_options(p)
    p.add_argument("--key", help="key column(s), comma separated, for a row-level comparison")
    p.add_argument("--sample", type=whole_number(0), default=5, help="example rows to show (5)")
    p.add_argument(
        "--timeout", type=positive_float, default=600.0, help="seconds allowed per query (600)"
    )
    p.add_argument(
        "--fail-on",
        choices=("never", "major", "moderate"),
        default="never",
        help="exit 1 when a column drifts this much or the schema changed (default: never)",
    )
    _add_report_options(p)
    return parser


def write_output(path: str, text: str) -> None:
    """Write ``text`` to ``path`` atomically; ``-`` means standard output."""
    if path == "-":
        sys.stdout.write(text)
        return
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path):
        raise ConfigError(f"{path}: is a folder, cannot write a report there")
    if not os.path.isdir(folder):
        raise ConfigError(f"{folder}: folder does not exist")
    try:
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".rowcheck-", suffix=".tmp")
        try:
            # newline="" keeps the text exactly as built (CSV exports use CRLF).
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            # mkstemp creates the file as 0600; give it the usual permissions.
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp, 0o666 & ~umask)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    except OSError as exc:
        raise ConfigError(f"{path}: cannot write ({exc.strerror or exc})") from None


def _stdout_formats(args: argparse.Namespace) -> None:
    targets = [name for name in ("html", "md", "junit", "out") if getattr(args, name, None) == "-"]
    if len(targets) > 1:
        raise UsageError("only one output can go to stdout ('-')")
    args.quiet_stdout = bool(targets)


def cmd_profile(args: argparse.Namespace) -> int:
    null_words = DEFAULT_NULL_WORDS | frozenset(args.null)
    prof = profile_path(args.data, args.table, args.encoding, args.delimiter, null_words)
    if args.html:
        write_output(args.html, report.profile_html(prof.data))
    if args.md:
        write_output(args.md, report.profile_markdown(prof.data))
    if not args.quiet_stdout:
        if args.json:
            sys.stdout.write(json.dumps(prof.data, indent=2, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(report.profile_text(prof.data))
    return EXIT_OK


def cmd_suggest(args: argparse.Namespace) -> int:
    prof = profile_path(args.data, args.table, args.encoding, args.delimiter)
    write_output(args.out, suggest_rules(prof.data, args.name))
    return EXIT_OK


def _parse_refs(pairs: list[str]) -> dict[str, str]:
    refs: dict[str, str] = {}
    for pair in pairs:
        name, sep, path = pair.partition("=")
        if not sep or not name or not path:
            raise UsageError(f"--ref needs NAME=PATH (got {pair!r})")
        if name in refs:
            raise UsageError(f"--ref names the table {name!r} twice")
        refs[name] = path
    return refs


def _slug(index: int, name: str) -> str:
    return f"{index:02d}-" + (re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60] or "rule")


def cmd_check(args: argparse.Namespace) -> int:
    rule_file = load_rule_file(args.rules)
    refs = _parse_refs(args.ref)
    default = rule_file.default_table
    if args.data is None and default not in rule_file.tables and default not in refs:
        raise UsageError(f"no data file given and the rule file has no [tables.{default}] entry")
    if args.failed_rows and os.path.isfile(args.failed_rows):
        raise UsageError(f"{args.failed_rows}: is a file, --failed-rows needs a folder")
    with Workspace(rule_file.null_values) as ws:
        if args.data is not None:
            ws.add(default, args.data, args.table, args.encoding, args.delimiter)
        for name, path in refs.items():
            if name not in ws.tables:
                ws.add(name, path)
        for name, spec in rule_file.tables.items():
            if name not in ws.tables:
                ws.add(name, spec.path, spec.table, spec.encoding, spec.delimiter)
        results = run_rules(rule_file.rules, ws, args.sample, args.timeout, args.now)
        exported = []
        if args.failed_rows:
            try:
                os.makedirs(args.failed_rows, exist_ok=True)
            except OSError as exc:
                raise ConfigError(
                    f"{args.failed_rows}: cannot create folder ({exc.strerror or exc})"
                ) from None
            for rule, result in zip(rule_file.rules, results, strict=True):
                if result.status in ("fail", "warn") and result.failing:
                    columns, rows = export_failures(
                        rule, ws, args.max_failed_rows, args.timeout, args.now
                    )
                    target = os.path.join(args.failed_rows, _slug(rule.index, rule.name) + ".csv")
                    write_output(target, rows_to_csv(columns, rows))
                    exported.append(target)
        tables = {
            name: {"source": t.source, "columns": len(t.columns), "rows_loaded": t.rows_loaded}
            for name, t in ws.tables.items()
        }
    if args.junit:
        write_output(args.junit, report.check_junit(results))
    if args.html:
        write_output(args.html, report.check_html(results))
    if args.md:
        write_output(args.md, report.check_markdown(results))
    if not args.quiet_stdout:
        if args.json:
            payload = {
                "rowcheck_version": __version__,
                "rules_file": args.rules,
                "tables": tables,
                "summary": report.summarise(results),
                "results": [r.to_dict() for r in results],
                "failed_rows_files": exported,
            }
            sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n")
        else:
            sys.stdout.write(report.check_text(results, args.show_sql))
            for path in exported:
                sys.stdout.write(f"failing rows written to {path}\n")
    return exit_status(results)


def cmd_diff(args: argparse.Namespace) -> int:
    key = None
    if args.key is not None:
        key = [c.strip() for c in args.key.split(",") if c.strip()]
        if not key or len(set(key)) != len(key):
            raise UsageError("--key needs one or more different column names, comma separated")
    old = profile_path(args.old, args.table, args.encoding, args.delimiter)
    new = profile_path(args.new, args.table, args.encoding, args.delimiter)
    result = diff_profiles(old, new)
    if key:
        for label, prof in (("old", old), ("new", new)):
            names = [c["name"] for c in prof.data["columns"]]
            for column in key:
                if column not in names:
                    raise UsageError(f"--key: the {label} file has no column {column!r}")
        with Workspace() as ws:
            ws.add("old", args.old, args.table, args.encoding, args.delimiter)
            ws.add("new", args.new, args.table, args.encoding, args.delimiter)
            result["key_diff"] = key_diff(ws, key, args.sample, args.timeout)
    if args.html:
        write_output(args.html, report.diff_html(result))
    if args.md:
        write_output(args.md, report.diff_markdown(result))
    if not args.quiet_stdout:
        if args.json:
            sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n")
        else:
            sys.stdout.write(report.diff_text(result))
    if args.fail_on != "never":
        levels = ("major",) if args.fail_on == "major" else ("major", "moderate")
        if result["schema_changed"] or result["worst_verdict"] in levels:
            return EXIT_FAILED
    return EXIT_OK


COMMANDS = {"profile": cmd_profile, "suggest": cmd_suggest, "check": cmd_check, "diff": cmd_diff}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # A Windows console may not be UTF-8; never crash on a character it cannot show.
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="backslashreplace")
    try:
        _stdout_formats(args)
        return COMMANDS[args.command](args)
    except RowcheckError as exc:
        print(f"rowcheck: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("rowcheck: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        with contextlib.suppress(OSError):
            sys.stderr.close()
        return EXIT_OK
