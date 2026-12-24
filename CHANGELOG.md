# Changelog

## 0.1.0 - 2026-12-24

First release.

- `rowcheck profile`: one-pass, bounded-memory profile of a CSV file or SQLite
  table. Per column: inferred type, missing and blank rate, distinct count
  (exact up to 10,000 values, HyperLogLog above), min/max/mean/stddev,
  quantiles (exact, or DDSketch above 10,000 values), top values (exact, or
  Misra-Gries), length range, date formats, e-mail, numbers stored as text,
  leading/trailing spaces, spellings that differ only by case.
- CSV reading: encoding and delimiter detection, BOM, CRLF, quoted line
  breaks, ragged rows, blank lines, duplicate or empty column names.
- `rowcheck check`: twelve rule types declared in TOML (not null, unique,
  accepted values, range, regex, type, row count, freshness, foreign key,
  conditional, duplicate rows, custom SQL). Every rule compiles to a SQL query
  that returns the failing rows and runs on a read-only SQLite connection with
  an authorizer, a time limit and a row cap.
- `rowcheck suggest`: starter rule file from a profile, with a confidence note
  per rule.
- `rowcheck diff`: schema changes, row count, missing-rate changes, per-column
  drift (population stability index, Kolmogorov-Smirnov or chi-square), new
  and vanished category values, and key-level added/removed/changed rows.
- Output as text, JSON, Markdown, JUnit XML and a self-contained HTML page
  with a hash-based Content-Security-Policy and inline SVG histograms.
  Failing rows export to CSV with a formula-injection guard.
- Scripts for the published measurements: sketch accuracy against exact
  answers, a seeded planted-error test, and a throughput benchmark.
