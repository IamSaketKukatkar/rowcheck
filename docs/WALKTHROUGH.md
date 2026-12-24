# Walkthrough

How rowcheck works, file by file, in the order data flows through it. At the
end: likely interview questions with honest answers.

## The big picture

```
                      +--> profile.py --> suggest.py (starter rules)
                      |        |
file --> reader.py ---+        +--------> diff.py (two profiles -> drift)
  CSV or SQLite       |
                      +--> store.py --> rules.py --> check.py --> report.py / csvsafe.py
                           load into     rule ->      run the      text, JSON, Markdown,
                           SQLite        SQL          SQL          JUnit, HTML, CSV
```

There are two paths:

* **Profile path** (`profile`, `suggest`, first half of `diff`): the file is
  read once, row by row, and never stored. Memory stays small however big
  the file is.
* **Check path** (`check`, key-level half of `diff`): the file is loaded into
  a temporary SQLite database on disk, and every rule becomes one SQL query.

`cli.py` wires both together.

## 1. `reader.py`: getting rows out of messy files

**`open_reader(path, table, encoding, delimiter)`** looks at the first 16
bytes. If they are `SQLite format 3\0` it is a database, otherwise a CSV.
Checking the bytes instead of the file extension means a `.db` file called
`data.bin` still works.

**`check_readable_file`** turns "missing", "is a folder" and "permission
denied" into an `InputError` with one clear line. The folder check comes
first because on Windows opening a folder raises "permission denied", which
would be a confusing message.

**`sniff_encoding(sample, complete)`** decides the text encoding from the
first 256 KB:

* `EF BB BF` at the start means UTF-8 with a byte order mark (BOM). The
  `utf-8-sig` codec removes the BOM, so it does not end up glued to the first
  column name.
* `FF FE` or `FE FF` means UTF-16.
* Otherwise it tries to decode the sample as UTF-8. If that works, UTF-8. If
  not, it falls back to `cp1252` (the usual "Excel on Windows" encoding).
* The sample may end in the middle of a multi-byte character. An
  *incremental* decoder with `final=False` accepts that. If the sample is the
  whole file, `final=True` is used so a broken last byte is noticed.

**`sniff_delimiter(text)`** tries comma, semicolon, tab and pipe. It walks the
sample one character at a time, keeps track of whether it is inside double
quotes, and counts each candidate per record. The winner is the candidate for
which the largest share of records have the same non-zero count. Python's
`csv.Sniffer` exists but guesses wrong on real files often enough that I wrote
this simple rule instead.

**`clean_header`** strips spaces from column names, gives empty names a name
(`column_3`), and renames duplicates (`id`, `id_2`). Each fix is recorded and
shown in the profile.

**`Reader.chunks(size)`** is a generator that yields lists of rows. For CSV:

* The file is opened with `newline=""`, which tells Python not to touch line
  endings. The `csv` module then handles `\r\n`, `\r` and `\n` itself, and a
  line break *inside a quoted cell* stays inside that cell.
* `errors="replace"` turns bytes that are not valid in the encoding into
  `U+FFFD` instead of crashing; the profiler counts those.
* A row with too few fields is padded with empty cells; a row with too many
  is cut. Both are counted (`short_rows`, `long_rows`) and the first five line
  numbers are kept as examples. Blank lines are skipped and counted.
* `csv.field_size_limit` is 1 MB per cell. A bigger cell raises `csv.Error`,
  which becomes a one-line error with the line number.

**`quote_ident(name)`** wraps a table or column name in double quotes and
doubles any double quote inside it. This is the standard SQL way to make any
string a safe identifier. It rejects empty names and NUL characters.

**`sqlite_uri(path)`** builds `file:///...?mode=ro`. Opening a database
through that URI makes SQLite itself refuse writes.

## 2. `sketches.py`: three small-memory summaries, written from scratch

**`hash64(value)`** is the first 8 bytes of BLAKE2b. Python's built-in
`hash()` is randomised per process, which would make results change from run
to run; this hash is stable.

**`HyperLogLog`** estimates the number of different values.

* `add`: hash the value to 64 bits. The top 14 bits pick one of 16,384
  *registers*. In the other 50 bits, count how many zero bits come before the
  first one bit, plus one (the *rank*). Keep the largest rank ever seen in
  that register.
* Why this works: a hash that starts with `k` zero bits happens once in `2^k`
  values. If a register has seen rank 10, roughly a thousand different values
  were routed to it.
* `count`: builds a histogram of register values and applies Ertl's improved
  estimator (the `_sigma` and `_tau` helper functions). The original 2007
  estimator needs a special case for small counts and has a bump where the two
  formulas meet; Ertl's formula does not.
* `merge`: take the larger register value position by position. The result
  equals the sketch of both streams together.
* Memory is 16 KB per column. The paper's typical error is `1.04 / sqrt(m)`,
  which is 0.81% for 16,384 registers.

**`DDSketch`** estimates quantiles.

* Buckets grow by a constant factor `gamma = (1 + alpha) / (1 - alpha)`
  (about 1.02 for `alpha = 0.01`). Bucket `i` holds values in
  `(gamma^(i-1), gamma^i]`. The bucket number of `x` is
  `ceil(log(x) / log(gamma))`.
* The reported value for a bucket is `2 * gamma^i / (gamma + 1)`, which is at
  most 1% away from anything in the bucket. So every quantile is within 1% of
  the true value, *in relative terms*, whether the value is 0.3 or 3 million.
* Negative numbers use a second dictionary of buckets, zero has its own
  counter.
* `add(x, weight)` takes a weight, so "the value 2.5 appeared 40,000 times in
  this chunk" is one update.
* `compact()` merges the buckets nearest to zero if more than 2,048 are in
  use. That only costs accuracy for the very smallest magnitudes.
* `buckets()` returns buckets in value order with a key that is the same for
  any two sketches with the same `alpha`. `diff.py` uses that to compare two
  sketches bucket by bucket.

**`HeavyHitters`** (Misra-Gries) keeps the most frequent values. Counts live
in a dictionary. When it grows past `2k` entries, the count of the `(k+1)`-th
largest is subtracted from everything and entries at or below zero are
dropped. Every count is therefore a lower bound and `error` says by how much
it can be too low.

## 3. `profile.py`: one pass, bounded memory

**`ColumnProfile`** holds the state for one column. It starts in *exact mode*:

* `update(values)` receives one chunk of the column (10,000 cells) and does
  `self.exact.update(values)`, a `collections.Counter` update that runs in C.
  For a column like `payment_type` with six different values that is all the
  work there is.
* If the counter passes 10,000 different values (or 4 MB of text),
  `_spill()` pours it into the three sketches and the column continues in
  *sketch mode*. In sketch mode `update` first collapses the chunk with
  `Counter(values)` and then calls `_add(value, count)` once per different
  value in the chunk, so repeated values are still cheap.

**`_add(value, count)`** is where a value is examined:

1. Empty, only spaces, or a null word (`NA`, `NULL`, `N/A`, ...) are counted
   as missing and nothing else happens.
2. Leading or trailing spaces are counted (`padded`).
3. `classify(text)` returns integer, float, boolean, date, datetime or string
   using a few regular expressions, plus the date format label.
4. Numbers update the running mean and variance (weighted Welford update, so
   no list of values is kept) and go into the DDSketch.
5. ISO dates update a text min/max (ISO dates sort correctly as text).
6. Strings are tested for e-mail shape and for "number stored as text"
   (`$1,200.50`, `45%`, `(120)`).

**`finish()`** turns the state into a plain dictionary. In exact mode
everything, including quantiles and the "same value in different upper/lower
case" check (`_case_variants`), is computed exactly from the counter. In
sketch mode the distinct count comes from HyperLogLog, quantiles from
DDSketch and top values from Misra-Gries, and the output says so.

**`_infer_type`** reports a type only if every non-missing value fits it.
If at least 95% fit, it says `mostly integer` and `_notes` lists the values
that do not fit with examples. That wording is how the Stack Overflow
`YearsCode` column ("17", "Less than 1 year") shows up.

**`profile_reader`** is the main loop: for each chunk, `zip(*chunk)` turns
rows into columns, and each column tuple goes to its `ColumnProfile`.

## 4. `store.py`: one read-only SQLite connection for all checks

**`Workspace`** owns a temporary folder with one SQLite file.

* `add(name, path)` registers a table. A CSV is loaded with `executemany`
  in chunks (`journal_mode = OFF`, `synchronous = OFF`: it is a throwaway
  database, so durability is not needed). A SQLite file is not copied; it is
  remembered and attached later.
* **`make_converter`** decides what each CSV cell becomes: empty (or a
  configured null word) becomes `NULL`; `42` becomes an INTEGER; `3.5` becomes
  a REAL; everything else stays TEXT exactly as written. `007`, `+5` and `1e5`
  stay text on purpose. The table columns are declared *without a type*, so
  SQLite stores each value as given and `typeof(col)` later tells a rule what
  each cell really is. That one function is what makes the type and range
  rules plain SQL.
* **`_keep_zero_padded_columns_as_text`** fixes one side effect: in a
  postcode column `00501` stays text but `10001` would become a number. One
  scan finds columns that contain zero-padded digit strings and turns their
  integers back into text.
* **`connection()`** closes the loading connection and opens the same file
  again with `mode=ro`. Then it attaches every SQLite source read-only,
  creates a temporary view per attached table so rules can use plain names,
  registers the `regexp` function, and installs two guards:
  * **`_authorizer`**: SQLite calls this while it compiles a statement, once
    per thing the statement wants to do. It allows SELECT, reading columns,
    recursive queries and a fixed list of functions (`ALLOWED_FUNCTIONS`).
    Everything else (INSERT, UPDATE, DELETE, DROP, ATTACH, PRAGMA,
    `load_extension`) is denied, so the statement fails before it runs.
  * **`_tick`**: a progress handler called every 20,000 SQLite instructions.
    If the deadline has passed it returns 1 and SQLite stops the query.
* **`query(sql, params, timeout, max_rows)`** sets the deadline, runs one
  statement, and fetches at most `max_rows` rows.

## 5. `sqltext.py`: the only place SQL text is built

Seven small functions (`select`, `subquery`, `count_of`, `first_rows`,
`insert_row`, `integers_to_text`, `view_of`). They only ever receive names
that went through `quote_ident` and fixed SQL written in the code. Values
never pass through them; values are bound parameters. Keeping this in one
file means one place to audit, and it is the only place with the scanner
suppression comments.

## 6. `rules.py`: from TOML to SQL

**`load_rule_file` / `parse_rules`** read the TOML with the standard library's
`tomllib` and validate everything up front: unknown keys are errors (a typo
such as `colum` must not silently disable a rule), regular expressions are
compiled once to check them, `min` must not exceed `max`, and a `sql` rule
must be a single `SELECT` or `WITH` statement.

**`compile_rule(rule, tables, now)`** returns the SQL and its parameters. The
contract is the same for every rule type: **the query returns the rows that
break the rule.** Zero rows means pass. The README shows the SQL for each
type; the interesting ones:

* `unique` uses `COUNT(*) OVER (PARTITION BY key)` so the result is the
  actual rows, with all their columns, not just the repeated key values.
* `duplicate_rows` uses `ROW_NUMBER() OVER (PARTITION BY every column)` and
  keeps row numbers above 1, so only the extra copies are reported.
* `foreign_key` is an anti-join: `LEFT JOIN` the parent and keep child rows
  where the parent side is `NULL`.
* `type = date` compares `date(col)` with `col`. SQLite turns `2026-02-30`
  into `2026-03-02`, so a date that does not exist fails the comparison.
* `conditional` ends in `(then) IS NOT TRUE`, so a `NULL` in the "then" part
  counts as a failure instead of slipping through.
* `row_count` and `freshness` use `HAVING` on an aggregate, so they return one
  row when broken and none when fine.

**`coerce_value`** gives rule values the same treatment as CSV cells (the
text `"42"` becomes the number 42), so `accepted_values = ["1", "2"]` and
`[1, 2]` mean the same thing.

## 7. `check.py`: running rules

**`_run_one`** compiles the rule, then wraps its SQL without editing it:
`count_of(sql)` gives the number of failing rows and `first_rows(sql)` gives
a few examples. The outcome is `pass`, `fail`, `warn` (severity `warn`) or
`error` (the rule could not run: missing column, SQL error, timeout). The
tolerance is `max(max_failures, max_failure_rate * table rows)`.

**`exit_status`** returns 1 if any rule is `fail` or `error`. A rule that
could not run must not let a pipeline pass.

## 8. `suggest.py`: starter rules

**`suggest_rules(profile, table)`** writes TOML text. Each rule has a comment
with a confidence level and the evidence, for example
`# confidence: high. 0 of 1,218,731 rows were missing.` The logic is simple
on purpose:

* no missing values → `not_null`;
* exactly as many different values as rows → `unique` (high confidence if the
  count was exact, low if it came from HyperLogLog);
* a pure type → `type`;
* at most 25 different values → `accepted_values`;
* numbers → `range` with the observed min and max, marked low confidence
  because one snapshot's extremes are not business limits;
* every value looks like an e-mail → `regex`.

**`toml_string`** escapes any Python string as a TOML string, so a column
called `we"ird\name` still produces a valid file (there is a test for this).

## 9. `diff.py` and `stats.py`: what changed between two snapshots

**`diff_profiles(old, new)`** works from two profiles:

* schema: added, removed, reordered columns and changed types;
* row count change;
* per column: change in missing rate, and a drift measure.

**`categorical_drift`** (columns with up to 200 different values): PSI over
the categories, a chi-square test, and the lists of new and vanished values.

**`numeric_drift`** (number columns): the old snapshot's deciles become ten
bins; both sketches are poured into those bins; PSI is computed on the two
sets of shares. The Kolmogorov-Smirnov statistic is the largest gap between
the two cumulative curves, walked bucket by bucket over both sketches.

**`stats.py`** has the maths: `psi`, `ks_pvalue` (Kolmogorov series),
`chi2_sf` (regularised incomplete gamma function: a series for small `x`, a
continued fraction for large `x`) and `chi2_homogeneity`. The tests check
them against textbook critical values (3.841 for one degree of freedom at 5%,
and so on).

**`key_diff(workspace, key)`** loads both snapshots as tables `old` and `new`
and uses SQL: `NOT EXISTS` anti-joins for added and removed rows, an inner
join with `IS NOT` (the NULL-safe "differs") for changed rows, one
`SUM(o.col IS NOT n.col)` per column to say which columns changed, and
`GROUP BY key HAVING COUNT(*) > 1` to warn if the key is not actually unique.

## 10. `report.py` and `csvsafe.py`: output

* **Text** for the terminal, **JSON** for machines, **Markdown** for pull
  request comments, **JUnit XML** so CI systems show each rule as a test.
* **HTML**: `html_page` builds one self-contained file. Every value goes
  through `html.escape`. The Content-Security-Policy is
  `default-src 'none'; style-src 'sha256-...'`: nothing may load, and the only
  style allowed is the page's own style block, identified by its SHA-256
  hash. There is no script at all. Histograms are inline SVG rectangles
  (`svg_bars`) with no style attributes, because the policy would block them.
* **`csvsafe.neutralise`** puts an apostrophe in front of exported text cells
  that start with `=`, `+`, `-`, `@`, tab or carriage return. Without that, a
  value like `=HYPERLINK(...)` in the data would run as a formula when someone
  opens the failing-rows file in a spreadsheet. Plain numbers such as `-12.5`
  are left alone.

## 11. `cli.py`

`argparse` with four subcommands. Numeric flags have validators
(`--timeout 0` and `--sample -1` are usage errors, exit code 2).
`write_output` writes to a temporary file and renames it over the target, so
a crash never leaves half a report; `-` means standard output. `main` catches
`RowcheckError` (one line on stderr, exit 2) and `KeyboardInterrupt` (exit
130). The failing-rows file name is built from the rule's number and a
sanitised name, so a rule called `../../etc/passwd` cannot write outside the
chosen folder.

## 12. Everything outside the package

* `rowcheck/__init__.py` holds the version; `__main__.py` makes
  `python -m rowcheck` work; `errors.py` defines the three error classes
  (`RowcheckError` and its children `InputError` and `ConfigError`).
* `tests/` has one file per module (205 tests). `conftest.py` has helpers
  that write small CSV files and SQLite databases into pytest's temporary
  folder. The inputs are tiny, clearly synthetic files written by the tests
  themselves, plus the real 2,000-row samples from `examples/`. The tests
  avoid anything that only works on one operating system: paths come from
  `tmp_path`, files are written with explicit encodings and line endings,
  and the permission test is skipped on Windows.
* `examples/` has two real 2,000-row taxi samples, the real zone lookup
  table, a 20-rule file, and the saved output of each command.
* `scripts/sketch_accuracy.py` compares the sketches with exact answers,
  `scripts/planted_errors.py` is the seeded planted-error experiment,
  `scripts/bench.py` measures rows per second and peak memory, and
  `scripts/parquet_to_csv.py` converts the taxi Parquet files (the only
  script that needs a third-party package, `pyarrow`; the tool itself does
  not read Parquet).
* `docs/results/` holds what those scripts and the full-size runs produced:
  `FINDINGS.md` (observations with the hand-written SQL), `ACCURACY.md`,
  `PLANTED.md`, the drift report, two full profiles, the full check report
  and `DATASETS.md` (sources, sizes, licences).
* `pyproject.toml` declares no runtime dependencies; `pytest` and `ruff` are
  the development extras. `.github/workflows/ci.yml` runs lint, format check
  and tests on Linux, macOS and Windows with Python 3.11, 3.12 and 3.13, and
  a separate job runs `pip-audit` and `bandit`. Actions are pinned to commit
  hashes and the workflow only has read permission.

## Five interview questions, with honest answers

**1. Why does every rule compile to SQL instead of being checked in Python?**

Three reasons. First, it is explainable: I can show an interviewer or a data
owner the exact query, and they can paste it into any SQL console. Second,
uniqueness, duplicates and referential integrity need to compare a row with
*other* rows; a database does that with sorting and indexes on disk, where a
Python loop would need everything in memory. Third, one contract ("the query
returns the failing rows") makes counting, sampling and exporting the same
code for all twelve rule types. The cost: a CSV has to be loaded into SQLite
first, which takes time and disk space, and I am limited to what SQLite can
express.

**2. HyperLogLog gives an approximate count. When is that not good enough?**

When the question is "is this column a key?". A key needs *exactly* as many
different values as rows, and a 0.8% typical error cannot tell 1,000,000 from
999,990. That is why `suggest` marks a `unique` rule from a HyperLogLog count
as low confidence, and why the actual `unique` rule does not use the sketch
at all: it runs a window function in SQLite and is exact. The sketch is for
profiling ("about 1.8 million different pickup times"), not for proof.

**3. How do you know custom SQL cannot damage anything?**

Four layers. The rule file parser only accepts one statement that starts
with `SELECT` or `WITH`. The connection is opened with `mode=ro`, so SQLite
refuses writes at the file level. The authorizer denies everything except
reading and a fixed list of functions while the statement is compiled, which
covers `ATTACH`, `PRAGMA` and `load_extension`. And a progress handler stops
any query that runs past the time limit. The tests try `DELETE`, `DROP`,
`ATTACH`, `PRAGMA`, a write hidden behind a `WITH`, and an endless recursive
query, and also compare the bytes of a source database before and after. What
it does not do: limit memory, or stop a slow regular expression inside the
`regexp` function, because the progress handler only runs between SQLite
instructions.

**4. Why is the verdict in `diff` based on PSI and not on the p-value?**

With millions of rows a statistical test detects differences that do not
matter. Comparing two months of taxi trips, almost every column has a p-value
below 0.001, including ones whose distribution moved by a hair. A p-value
answers "is there any difference at all?", and with that much data the
answer is nearly always yes. PSI measures *how big* the shift is, so the
thresholds (0.10 and 0.25) mean the same thing for 2,000 rows and for 4
million. I still print the test statistic and p-value because people ask for
them. The thresholds themselves are a convention, and I say so in the output.

**5. What would you change to run this on 500 GB?**

The profile path would mostly survive, because the sketches merge: split the
file, profile the parts in parallel, merge the HyperLogLog registers and the
DDSketch buckets. That is exactly how Deequ runs its metrics on Spark. The
check path would not survive: loading 500 GB into one SQLite file is the
wrong tool. I would generate the same SQL for a warehouse (the queries use
standard window functions and joins; `typeof`, `GLOB` and the date trick are
SQLite-specific and would need a dialect layer) and push the work down to it,
which is what dbt tests do. I would also add what the big tools have and
this does not: a store of past results so a metric can be compared with its
own history, and incremental checks that only look at new partitions.
