"""Shared helpers. All test inputs are small synthetic files written here,
except ``examples/`` which holds a real, trimmed public data sample."""

from __future__ import annotations

import sqlite3
import tomllib
from pathlib import Path

import pytest

from rowcheck.check import run_rules
from rowcheck.rules import parse_rules
from rowcheck.store import Workspace

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def make_csv(tmp_path):
    """Write text to a file byte-for-byte (no newline translation)."""

    def _make(name: str, text: str, encoding: str = "utf-8") -> str:
        path = tmp_path / name
        path.write_bytes(text.encode(encoding))
        return str(path)

    return _make


@pytest.fixture
def make_db(tmp_path):
    def _make(name: str, script: str) -> str:
        path = tmp_path / name
        conn = sqlite3.connect(path)
        conn.executescript(script)
        conn.commit()
        conn.close()
        return str(path)

    return _make


@pytest.fixture
def run(make_csv):
    """Run rule TOML against CSV text tables; return results by rule name."""

    def _run(rules_toml: str, timeout: float = 30.0, **tables: str):
        rule_file = parse_rules(tomllib.loads(rules_toml))
        with Workspace(rule_file.null_values) as ws:
            for name, text in tables.items():
                ws.add(name, make_csv(f"{name}.csv", text))
            results = run_rules(rule_file.rules, ws, sample=5, timeout=timeout)
        return {r.name: r for r in results}

    return _run
