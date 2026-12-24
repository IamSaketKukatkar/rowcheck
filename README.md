# rowcheck

![CI](https://github.com/IamSaketKukatkar/rowcheck/actions/workflows/ci.yml/badge.svg)

**Data quality checks for CSV files and SQLite databases, where every check
is a SQL query you can read.** Profile a file, write rules in a small TOML
file, and get a pass/fail report with the failing rows. Python standard
library only, no dependencies to install.

```text
$ rowcheck check trips.csv --rules rules.toml
FAIL   trip distance is plausible  [range]  62 of 3,876,044 rows fail (0.0016%)
WARN   passenger count present  [not_null]  1,190,413 of 3,876,044 rows fail (30.7121%)
PASS   pickup zone exists  [foreign_key]  0 of 3,876,044 rows fail
```

## Why this exists

Most data bugs are not code bugs. A column that was always filled starts
arriving empty, a category gets a second spelling, a join silently drops rows
because the lookup table is behind. The dashboard still loads, the numbers
are just wrong.

The usual answer is a data testing tool such as Great Expectations, dbt
tests or Deequ. They are good, and they are also big: they assume a
warehouse, a Spark cluster or a project structure. I wanted to understand
what is actually inside such a tool, so I built a small one where nothing is
hidden:

* every rule compiles to **one SQL query that returns the failing rows**, and
  `--show-sql` prints it;
* the profiler uses the same streaming sketches the big tools use
  (HyperLogLog, a quantile sketch), written from scratch and **measured
  against exact answers on real data**;
* it runs on a laptop against a CSV somebody mailed you.

## Headline result

On one real month of New York yellow taxi trips (3,876,044 rows, September
2026), a 20-rule file found **1,190,413 rows (30.7%) with no passenger
count**, and the profile showed they are exactly the rows with
`payment_type = 0`. Every count rowcheck reported was re-derived by hand with
the `sqlite3` command line tool using separately written SQL, and all of them
matched. The full list of observations with the SQL is in
[docs/results/FINDINGS.md](docs/results/FINDINGS.md).

All numbers in this README come from runs on **24 Dec 2026** on an Apple M5
laptop (10 cores, 16 GB, macOS 26.6, Python 3.12.16, SQLite 3.55.0). The
machine was busy with other work the whole day (load average between 8 and
40), so the timings are on the slow side of what it can do.

## Quick start

```bash
git clone https://github.com/IamSaketKukatkar/rowcheck.git
cd rowcheck
python -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .

# 1. What is in this file?
.venv/bin/rowcheck profile examples/yellow_tripdata_2026-09_sample.csv

# 2. Write me a first draft of rules
.venv/bin/rowcheck suggest examples/yellow_tripdata_2026-09_sample.csv --out my_rules.toml

# 3. Run rules (exit code 1 if a rule fails)
.venv/bin/rowcheck check examples/yellow_tripdata_2026-09_sample.csv \
    --rules examples/taxi_rules.toml --now 2026-10-05

# 4. What changed between two snapshots?
.venv/bin/rowcheck diff examples/yellow_tripdata_2026-08_sample.csv \
    examples/yellow_tripdata_2026-09_sample.csv
```

It needs Python 3.11 or newer. The same commands work on a SQLite database
(`rowcheck profile shop.db --table orders`).

Every command can also write `--json`, `--html report.html` and
`--md report.md`; `check` adds `--junit results.xml` for CI systems and
`--failed-rows DIR` to export the failing rows of each rule as CSV. Use `-`
as the path to write to standard output.

## A real example run

The repository includes a 2,000-row sample of the September 2026 taxi file
(every 1,938th row of the real file) so the example can be reproduced
without downloading anything. Run on 24 Dec 2026:

```text
$ rowcheck check examples/yellow_tripdata_2026-09_sample.csv --rules examples/taxi_rules.toml --now 2026-10-05 --sample 2
PASS   has rows  [row_count]  ok
PASS   pickup time present  [not_null]  0 of 2,000 rows fail
PASS   pickup time is a real date and time  [type]  0 of 2,000 rows fail
PASS   pickup is in the file's month  [range]  0 of 2,000 rows fail
PASS   data is fresh  [freshness]  ok
PASS   vendor is a known code  [accepted_values]  0 of 2,000 rows fail
PASS   payment type is a known code  [accepted_values]  0 of 2,000 rows fail
PASS   store-and-forward flag is Y or N  [regex]  0 of 2,000 rows fail
FAIL   trip distance is plausible  [range]  1 of 2,000 rows fail (0.0500%)
      _row | trip_distance
      1853 | 54029.2
WARN   fare is not negative  [range]  7 of 2,000 rows fail (0.3500%)
      _row | fare_amount
      60 | -70
      491 | -85
PASS   passenger count is 0 to 9  [range]  0 of 2,000 rows fail
WARN   passenger count present  [not_null]  614 of 2,000 rows fail (30.7000%)
      _row | passenger_count
      1387 | NULL
      1388 | NULL
WARN   rate code is a known code  [accepted_values]  45 of 2,000 rows fail (2.2500%)
      _row | RatecodeID
      43 | 99
      130 | 99
PASS   pickup zone exists  [foreign_key]  0 of 2,000 rows fail
PASS   dropoff zone exists  [foreign_key]  0 of 2,000 rows fail
PASS   same cab, same pickup second, once  [unique]  0 of 2,000 rows fail
PASS   no repeated rows  [duplicate_rows]  0 of 2,000 rows fail
PASS   card payments have a tip of zero or more  [conditional]  0 of 2,000 rows fail
PASS   dropoff is not before pickup  [sql]  0 of 2,000 rows fail
WARN   trips with a fare but no distance  [sql]  63 failing rows
      _row | trip_distance | fare_amount | total_amount
      114 | 0 | 40 | 52.2
      181 | 0 | 18.95 | 23.94

FAILED: 20 rules, 15 passed, 1 failed, 4 warnings, 0 could not run
$ echo $?
1
```

Saved outputs of this run are in [`examples/`](examples/): the
[text](examples/check-output.txt), the [HTML report](examples/check-report.html),
the [JUnit file](examples/check-junit.xml), a
[profile](examples/profile-output.txt), a [diff](examples/diff-output.txt)
and the [suggested rules](examples/suggested_rules.toml).

## Results on real public data

Four public datasets, 6.3 million rows in the main runs. Sources, licences,
sizes and download commands are in
[docs/results/DATASETS.md](docs/results/DATASETS.md). The big files are not
in the repository.

### 1. Problems found, each verified by hand

These are observations about the files as published, not criticism of the
publishers. Both New York sources say the data is provided as collected.

| Dataset | Observation | Rows |
|---|---|---:|
| Taxi trips, Sep 2026 (3,876,044 rows) | no passenger count, all with `payment_type = 0` | 1,190,413 |
| | zero distance but a fare above 10 dollars | 128,160 |
| | rate code 99, which is not one of the six rate codes | 96,707 |
| | share vendor, both times, both zones and total with another row | 50,698 |
| | negative fare (lowest -1,800) | 14,190 |
| | trip distance above 200 miles (largest 232,644.8) | 62 |
| | pickup outside the file's month (earliest in 2009) | 22 |
| | pickup zone missing from the zone table | 0 |
| NYC collisions, 2012 to 2026 (2,314,710 rows) | borough given but zip code empty | 27,006 |
| | injured total differs from pedestrians + cyclists + motorists | 15,561 |
| | latitude and longitude both exactly 0 | 8,702 |
| | vehicle types written more than one way (`Sedan`, `SEDAN`, `sedan`) | 373 types |
| | longitude below -180 | 106 |
| | repeated `collision_id` | 0 |
| Stack Overflow survey 2023 (89,184 rows) | missing answers written as the word `NA`, not as an empty cell | 80 of 84 columns |
| | `YearsCode` holds text such as `Less than 1 year` in a number column | 1,321 |
| Our World in Data CO2 (56,269 rows) | repeated `(country, year)` | 0 |

For each line, [FINDINGS.md](docs/results/FINDINGS.md) shows the SQL I wrote
by hand and ran in the `sqlite3` shell on a separate import of the same file.
The hand count and the rowcheck count agreed every time.

### 2. Sketch accuracy against exact answers

| Sketch | Measured on | Result | What theory says |
|---|---|---|---|
| HyperLogLog (16,384 registers, 12 KB per column) | distinct count of 51 real columns, 10 thousand to 2.3 million distinct values each | largest error 1.41%, mean error 0.51% | standard error 0.81% |
| DDSketch-style quantile sketch (1% setting) | 217 quantiles from 31 real numeric columns | largest relative error 0.997% | at most 1% |

One honest catch: a relative-error sketch is poor for values in a narrow band
far from zero. For New York latitudes every quantile came back as 40.8568,
which is inside the 1% guarantee and tells you nothing. Details and the full
tables: [ACCURACY.md](docs/results/ACCURACY.md).

### 3. Planted-error test

I took the clean-looking part of the taxi month (2,437,463 rows), split it in
two, let `rowcheck suggest` write rules from one half, planted 11 kinds of
error into the other half (2,437 rows of each kind, seeded), and scored the
rules against the known row numbers.

| | Result |
|---|---|
| 10 kinds that break a rule exactly (missing value, duplicate key, duplicate row, bad category, gross range, bad format, wrong type, orphan key, broken condition, time order) | **100% recall** for each |
| "Subtle" range error (distance times 3, still a normal-looking distance) | **0% recall**: 0 of 2,437 found |
| Precision by rule type | 100% for nine types, **99.9% for range** (9 of 7,320 flagged rows had no planted error) |

The 100% lines mean the generated SQL is correct, not that the tool is
clever: a rule is a query, so it either matches or it does not. The 0% line
is the important one. A rule checker only finds what someone wrote a rule
for. The 9 false alarms all came from suggested range rules (min and max of
one half do not quite cover the other half), which is why `suggest` labels
them low confidence. Method, tables and caveats:
[PLANTED.md](docs/results/PLANTED.md).

### 4. Drift between two real months

`rowcheck diff` on the full August and September 2026 taxi files:

* rows 3,336,716 to 3,876,044 (+16.16%), no schema change;
* `request_source`: PSI 0.137, **moderate**, and its missing rate moved from
  72.40% to 69.30%;
* `passenger_count` and four other columns: missing rate moved together from
  27.61% to 30.71% (the `payment_type = 0` group grew);
* `payment_type` has a new value, `5`;
* fares moved up a little (mean 21.17 to 23.10) but PSI is 0.017, **stable**.

With 3 million rows every test has p < 0.001, even for `tolls_amount` whose
PSI is 0.000. That is why the verdict uses the size of the change (PSI and
missing-rate movement) and shows the p-value for information only. The
output explains its thresholds in plain English. Full table:
[drift_taxi_2026-08_to_2026-09.md](docs/results/drift_taxi_2026-08_to_2026-09.md).

The taxi files have no key column, so the key-level comparison
(`diff --key`) was tried on the planted-error pair instead (1.2 million rows
each, key `trip_id`, 81 s). It reported 2,437 keys removed (the ids that were
overwritten to make duplicate keys), warned that 4,874 key values in the new
file are not unique, and listed which columns changed on how many rows. The
two months above cannot show this feature, and unit tests cover the rest.

### Performance

Measured with `scripts/bench.py` (peak memory is the process's maximum
resident set size reported by the operating system):

| Command | Input | Time | Throughput | Peak memory |
|---|---|---:|---:|---:|
| `rowcheck profile` | four taxi months joined: 1.66 GB, 14,580,117 rows, 21 columns | 247.2 s | 58,976 rows/s (6.7 MB/s) | 49 MB |
| `rowcheck check`, 20 rules | one taxi month: 0.44 GB, 3,876,044 rows | 145.4 s | 26,659 rows/s | 82 MB |

Memory stays flat because the profiler reads in chunks and each column is
summarised by fixed-size sketches; `check` keeps the data in a temporary
SQLite file on disk, not in memory. The load average was 8 to 17 during
these runs, so a quiet machine would be faster. An earlier run of the same
profile under heavier load took 423.7 s with the same 50 MB peak. Pure
Python is the limit here: this is roughly 7 MB/s on one core, where a
columnar engine reads hundreds.

## Rules

Rules live in a TOML file. A short example:

```toml
default_table = "trips"

[tables.zones]                      # a second table, for foreign keys
path = "taxi_zone_lookup.csv"

[[rules]]
name = "trip distance is plausible"
type = "range"
column = "trip_distance"
min = 0
max = 200

[[rules]]
name = "pickup zone exists"
type = "foreign_key"
column = "PULocationID"
ref_table = "zones"
ref_column = "LocationID"

[[rules]]
name = "fare is not negative"
type = "range"
column = "fare_amount"
min = 0
severity = "warn"                   # report it, but do not fail the run

[[rules]]
name = "dropoff is not before pickup"
type = "sql"
query = """
SELECT rowid AS _row, tpep_pickup_datetime, tpep_dropoff_datetime
FROM trips
WHERE tpep_dropoff_datetime < tpep_pickup_datetime
"""
```

The complete file is [`examples/taxi_rules.toml`](examples/taxi_rules.toml).

| Rule type | Passes when |
|---|---|
| `not_null` | the column has no empty or blank cells |
| `unique` | no value (or combination of columns) appears twice |
| `accepted_values` | every value is in the list |
| `range` | every value is between `min` and `max` (numbers, or dates as text) |
| `regex` | every value matches the pattern |
| `type` | every value is an `integer`, `number`, `text`, `date`, `datetime` or `boolean` |
| `row_count` | the table has between `min` and `max` rows |
| `freshness` | the newest value in a date column is at most `max_age` old |
| `foreign_key` | every value exists in another table's column |
| `conditional` | rows that match `when` also match `then` |
| `duplicate_rows` | no row is an exact copy of another |
| `sql` | your own `SELECT` returns zero rows |

A rule can also take `severity = "warn"`, `max_failures` or
`max_failure_rate` (tolerate a known small number of bad rows) and a
`description`.

## The SQL behind each check

Every rule becomes one `SELECT` that returns the rows that break it. Zero
rows means the rule passes. The examples below are output of
`rowcheck check --show-sql` on the example rule file (long column lists
shortened); `?` marks a value that is passed separately as a
bound parameter and never pasted into the SQL text.

**`not_null`**: a plain filter. Blank strings count as missing.

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "passenger_count" IS NULL OR TRIM("passenger_count") = ''
```

**`unique`**: a window function. `GROUP BY ... HAVING COUNT(*) > 1` would
only give the duplicated *values*. `COUNT(*) OVER (PARTITION BY ...)` keeps
every row and writes the group size next to it, so the report can show both
copies. Rows where the whole key is missing are left out, the way a SQL
`UNIQUE` constraint does.

```sql
SELECT *
FROM (
  SELECT rowid AS "_row", *,
         COUNT(*) OVER (PARTITION BY "VendorID", "tpep_pickup_datetime", "total_amount") AS "_copies"
  FROM "trips"
  WHERE "VendorID" IS NOT NULL OR "tpep_pickup_datetime" IS NOT NULL OR "total_amount" IS NOT NULL
)
WHERE "_copies" > 1
```

**`duplicate_rows`**: `ROW_NUMBER()` partitioned by all columns. One copy of
each row gets number 1; only the extra copies (2, 3, ...) are reported, which
is exactly the set you would delete.

```sql
SELECT *
FROM (
  SELECT rowid AS "_row", *,
         ROW_NUMBER() OVER (PARTITION BY "VendorID", "tpep_pickup_datetime", ..., "request_source") AS "_copy"
  FROM "trips"
)
WHERE "_copy" > 1
```

**`foreign_key`**: an anti-join. `LEFT JOIN` keeps every child row; where no
parent matched, the parent's columns are `NULL`, and those are the orphans.
(I avoided `NOT IN (SELECT ...)` on purpose: if the parent column contains
one `NULL`, `NOT IN` returns no rows at all and the check passes silently.)

```sql
SELECT c.rowid AS "_row", c.*
FROM "trips" AS c
LEFT JOIN "zones" AS p
  ON c."PULocationID" = p."LocationID"
WHERE c."PULocationID" IS NOT NULL
  AND p."LocationID" IS NULL
```

**`accepted_values`** and **`range`**: filters with bound values. The
`typeof` test makes text in a number column fail the range rule; without it
SQLite would compare the text to the number and call it "greater".

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "RatecodeID" IS NOT NULL AND "RatecodeID" NOT IN (?, ?, ?, ?, ?, ?)
-- parameters: [1, 2, 3, 4, 5, 6]

SELECT rowid AS "_row", *
FROM "trips"
WHERE "trip_distance" IS NOT NULL
  AND (typeof("trip_distance") NOT IN ('integer', 'real') OR "trip_distance" < ? OR "trip_distance" > ?)
-- parameters: [0, 200]
```

**`conditional`**: "when A then B". `(B) IS NOT TRUE` is used, not `NOT (B)`,
because in SQL `NOT (NULL >= 0)` is `NULL`, which a `WHERE` drops. A missing
tip on a card payment should fail the rule, not slip through.

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE ("payment_type" = ?)
  AND ("tip_amount" >= ?) IS NOT TRUE
-- parameters: [1, 0]
```

**`row_count`** and **`freshness`**: an aggregate with `HAVING`, so the query
returns one row when the rule is broken and none when it holds.

```sql
SELECT MAX("tpep_pickup_datetime") AS "latest", ? AS "checked_at"
FROM "trips"
HAVING julianday(MAX("tpep_pickup_datetime")) IS NULL
    OR julianday(?) - julianday(MAX("tpep_pickup_datetime")) > ?
-- parameters: ['2026-10-05 00:00:00', '2026-10-05 00:00:00', 7.0]
```

**`regex`** uses SQLite's `REGEXP` operator with a Python function registered
on the connection. **`type`** uses `typeof()` and, for dates, the fact that
`date(x)` returns the same text only for a real calendar date (so
`2026-02-30` fails).

**`diff --key`** uses two anti-joins (`NOT EXISTS`) for added and removed
keys and an inner join with the null-safe comparison `IS NOT` for changed
rows, because `a <> b` is `NULL`, not true, when one side is `NULL`.

**`sql`**: your own query, wrapped as a subquery so a row limit can be
applied. It runs under the restrictions described below.

## How it works

```text
CSV file ──> reader ──> profiler ──> profile (types, missing, distinct, quantiles, patterns)
   │        (sniffs encoding,          │
   │         delimiter, BOM,           ├──> suggest ──> starter rules.toml
   │         line ends)                └──> diff     ──> drift report
   │
   └──> temporary SQLite database ──> rules.toml compiled to SQL ──> results ──> text / JSON / JUnit / Markdown / HTML
        (SQLite inputs are attached read-only)
```

1. **Reader.** Looks at the first 256 KB to detect the encoding (BOM, then
   UTF-8, then Windows-1252), the delimiter and the line endings, then
   streams rows in chunks. Rows with too few or too many cells are counted
   and padded or trimmed, not dropped.
2. **Profiler.** One pass, bounded memory. Each column keeps exact counts
   until it passes 10,000 distinct values or 4 MB, then switches to a
   HyperLogLog (distinct count), a DDSketch-style sketch (quantiles) and a
   Misra-Gries summary (top values). The report says "exact" or "estimated"
   next to every such number.
3. **Store.** `check` loads the CSV into a temporary SQLite database. Cells
   that are written as plain numbers become numbers; everything else stays
   text; empty cells become `NULL`. A column with zero-padded values such as
   zip code `00501` is kept as text.
4. **Rules.** Parsed with the standard library's `tomllib`, validated with
   messages that name the rule and the field, and compiled to SQL.
5. **Reports.** The HTML report is one file with no scripts, no external
   resources and a Content-Security-Policy of `default-src 'none'` plus the
   hash of its one style block. Histograms are inline SVG.

More detail, file by file, is in [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md).

## Design decisions and trade-offs

**SQLite as the engine.** It ships with Python, it has window functions, and
analysts already know its SQL. The cost is a load step (most of the `check`
time above) and SQLite's loose typing, which the generated SQL has to guard
against with `typeof()`.

**A rule is a query that returns failing rows.** This is the dbt convention.
It makes each rule easy to explain, test and copy into another database. The
cost is that some checks (for example "the mean is between 10 and 20") are
less natural; they need the `sql` rule.

**Sketches written from scratch.** Using a library would be the right choice
at work. Writing them was the point here, and the accuracy table is the
evidence that they work. Small columns stay exact, so the sketches only take
over where exact counting would use too much memory.

**Identifiers quoted, values bound.** Column and table names from the rule
file are written inside double quotes with embedded quotes doubled, and a
rule that names a column the table does not have is reported as "could not
run" without touching the database. Values never appear in the SQL text.

**Custom SQL is treated as untrusted.** A rule file may come from a
colleague or a pull request, so the `sql` rule runs on a connection where

* an SQLite authorizer callback allows only `SELECT`, reads and a fixed list
  of functions (no `ATTACH`, no `PRAGMA`, no writes, no `load_extension`);
* source databases are opened read-only (`mode=ro`);
* a progress handler stops the query after `--timeout` seconds;
* at most a fixed number of rows are fetched.

The SQLite documentation recommends exactly this combination for untrusted
SQL (authorizer plus resource limits). It is defence in depth, not a sandbox:
see limitations.

**Failing-row CSVs are made safe for spreadsheets.** If a data cell starts
with `=`, `+`, `-`, `@`, tab or carriage return, Excel and similar programs
may run it as a formula when the exported CSV is opened, which can leak data
or run commands (OWASP calls this CSV injection). Data that fails a quality
check is exactly where a stray `=HYPERLINK(...)` would sit. So those cells
get a leading single quote, as OWASP suggests. Plain negative numbers such
as `-70` are left alone, otherwise every refund would be turned into text.

**Warnings do not fail the run.** `severity = "warn"` exists because real
data has known, accepted problems (negative fares are refunds). A check that
always fails gets ignored.

**No statistical verdict from p-values.** See the drift section: with
millions of rows everything is "significant". PSI thresholds (0.10 and 0.25)
are a rule of thumb from credit scoring, and the report says so.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | ran fine; for `check`, every rule passed (warnings allowed) |
| 1 | `check`: at least one rule failed or could not run (for example it names a column that is not in the table). `diff --fail-on moderate` or `major`: drift at that level, or a schema change |
| 2 | usage error: bad flag, missing or unreadable file, invalid rule file |
| 130 | interrupted with Ctrl-C |

Errors are one plain line on standard error, for example
`rowcheck: error: nope.csv: file not found` or
`rowcheck: error: rules.toml: rule 1 (range:fare): needs min, max or both`.

## Limitations

Things this tool does not do, or does badly:

* **It is not Great Expectations, dbt or Deequ.** Those run inside a
  warehouse or on Spark against tables of any size, keep a history of
  results, have many more checks, and are maintained by teams. rowcheck
  handles one machine and files up to a few gigabytes, keeps no history
  between runs, and has 12 rule types.
* **Speed.** About 59,000 rows per second for profiling and 27,000 for a
  check, single core, pure Python. A 100 GB file is out of reach.
* **`check` needs disk space** for the temporary SQLite copy of a CSV
  (roughly the size of the CSV).
* **It only finds what a rule describes.** The planted-error test found 0 of
  2,437 subtly wrong distances. There is no anomaly detection.
* **Suggested rules are guesses** from one snapshot. In the planted test the
  suggested range rules flagged 9 real rows that were fine.
* **Sketch estimates.** Distinct counts above 10,000 are estimates (largest
  measured error 1.41%). Quantiles above that size have 1% *relative* error,
  which is poor for values in a narrow band far from zero, such as latitude.
  Top values above that size are heavy hitters, with approximate counts.
* **Type inference is simple.** Dates are recognised in a handful of common
  formats; ISO dates only for the `date`/`datetime` rule types. No time
  zones. No currency or thousands-separator parsing: `1,234` is text.
* **Encodings.** UTF-8 (with or without BOM), UTF-16 with BOM, and
  Windows-1252 as a fallback. Anything else needs `--encoding`. A file that
  is not UTF-8 is *assumed* to be Windows-1252, which can be wrong.
* **A blank line in a one-column CSV** is read as a blank line, not as a row
  with a missing value.
* **Spelling variants.** The profiler reports values that differ only by
  case or outer spaces (`Sedan`/`SEDAN`). It does not find typos
  (`Illness`/`Illnes`).
* **The custom SQL guard is not a security boundary** you should bet a
  production database on. It blocks writes and dangerous functions and stops
  long queries, but an expensive query can still use CPU until the timeout.
  Run rule files you did not write the same way you would run any script
  you did not write.
* **Drift on small samples is noisy.** With 2,000 rows, a numeric column
  with few distinct values is compared as categories and "new value"
  messages appear that mean nothing (see `examples/diff-output.txt`).
* **Tested on macOS only by me.** The CI file runs the tests on Linux, macOS
  and Windows with Python 3.11 to 3.13, but CI has not run yet because the
  repository has not been pushed. Peak-memory measurement in
  `scripts/bench.py` is POSIX only.
* **The planted-error test is my own filter against my own rules**, so its
  low false-alarm rate is partly by construction.

## Prior art

rowcheck is a small study of ideas from these projects and papers. I opened
each link on 24 Dec 2026 while writing this.

* **Great Expectations** describes its Expectations as unit tests for data.
  The idea of a named, readable expectation per column comes from there.
  <https://github.com/great-expectations/great_expectations>
* **dbt data tests** are "select statements that seek to grab 'failing'
  records", with four built-in generic tests (`unique`, `not_null`,
  `accepted_values`, `relationships`). rowcheck's rule contract and four of
  its rule types are the same idea.
  <https://docs.getdbt.com/docs/build/data-tests>
* **Deequ** (Amazon) computes data quality metrics on Spark and adds
  profiling, constraint suggestion and anomaly detection.
  <https://github.com/awslabs/deequ>. The paper behind it: Schelter, Lange,
  Schmidt, Celikel, Biessmann, Grafberger, "Automating Large-Scale Data
  Quality Verification", PVLDB 11(12), 2018.
  <https://www.vldb.org/pvldb/vol11/p1781-schelter.pdf>. `suggest` is a much
  simpler version of its constraint suggestion.
* **HyperLogLog**: Flajolet, Fusy, Gandouet, Meunier, "HyperLogLog: the
  analysis of a near-optimal cardinality estimation algorithm", AofA 2007.
  <https://algo.inria.fr/flajolet/Publications/FlFuGaMe07.pdf>. The
  estimator I use is the improved one from Ertl, "New cardinality estimation
  algorithms for HyperLogLog sketches", 2017, <https://arxiv.org/abs/1702.01284>,
  which needs no special case for small counts.
* **DDSketch**: Masson, Rim, Lee, "DDSketch: A Fast and Fully-Mergeable
  Quantile Sketch with Relative-Error Guarantees", PVLDB 12(12), 2019.
  <https://arxiv.org/abs/1908.10693>. My quantile sketch follows its
  logarithmic bucket idea.
* **SQLite authorizer callbacks**, for running untrusted SQL:
  <https://www.sqlite.org/c3ref/set_authorizer.html>
* **OWASP, CSV Injection**: <https://owasp.org/www-community/attacks/CSV_Injection>
  (it redirected to `community.owasp.org` when I opened it).

Not opened: the original Misra-Gries heavy hitters paper (1982) and a primary
source for the PSI thresholds. I implemented both from general knowledge and
say so here instead of citing something I did not read.

## Project layout

```text
rowcheck/
  cli.py        command line, exit codes, output files
  reader.py     CSV sniffing and streaming, SQLite helpers, identifier quoting
  sketches.py   HyperLogLog, quantile sketch, heavy hitters
  profile.py    streaming column profiler
  store.py      temporary SQLite workspace, read-only connections, SQL guard
  sqltext.py    the only place SQL text is put together
  rules.py      TOML rule files and the rule-to-SQL compiler
  check.py      runs rules, exports failing rows
  diff.py       snapshot comparison: schema, drift, key-level changes
  stats.py      PSI, Kolmogorov-Smirnov, chi-square
  suggest.py    starter rules from a profile
  report.py     text, Markdown, JUnit and HTML output
  csvsafe.py    spreadsheet formula guard for exported CSV
tests/          205 tests
examples/       real sample data, a rule file, saved outputs
scripts/        accuracy, planted-error and benchmark scripts
docs/           walkthrough and the full results
```

## Running the tests

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## Licence

MIT. See [LICENSE](LICENSE). The sample data in `examples/` comes from the
NYC Taxi and Limousine Commission's public trip records.
