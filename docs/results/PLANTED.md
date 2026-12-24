# Planted-error test

Run on 24 Dec 2026 with `scripts/planted_errors.py` (seed 20261224) on the
September 2026 yellow taxi file. The question: if known errors are put into
real data, do the rules find them, and do they flag anything else?

## Method

1. **Prepare.** Of the 3,876,044 real rows, keep the 2,437,463 that pass a
   strict plausibility filter (the function `is_plausible` in the script:
   no empty cells, known codes, positive fare and distance, pickup inside the
   month, trip between one minute and six hours, and so on). Drop the mostly
   empty `request_source` column and add the row's position in the original
   file as `trip_id`, the only made-up column. Split alternate rows into a
   *reference* half (1,218,731 rows) and a *target* half (1,218,732 rows).
2. **Rules.** Run `rowcheck suggest` on the reference half only. That gave
   62 rules. Add 6 hand-written rules that a profile cannot guess (key is
   unique, no repeated rows, timestamp format, pickup zone exists, cash trips
   record no tip, dropoff not before pickup), 68 in total. The rules never
   see the target half before the test.
3. **Plant.** Put 11 kinds of error into the target half, 2,437 rows of each
   kind (0.2% of the rows), each kind into different rows chosen with a
   seeded random generator. The row numbers are saved as the ground truth.
4. **Score.** Run the rules on the planted file and compare the flagged row
   numbers with the truth. Also run them on the untouched target half to see
   what they flag when nothing was planted.

| Planted error | What was changed |
|---|---|
| missing | `passenger_count` emptied |
| duplicate_key | `trip_id` overwritten with another row's id (so both rows of each pair count: 4,874 rows) |
| duplicate_row | an exact copy of the row appended to the file |
| bad_category | `payment_type` set to 7 or `VendorID` set to 9 |
| range_gross | 5,000 miles added to `trip_distance`, or the fare made negative |
| range_subtle | `trip_distance` multiplied by 3 (still inside the range seen in the data) |
| bad_format | pickup time rewritten as `09/14/2026 08:31` |
| wrong_type | ` USD` appended to `tolls_amount` |
| orphan_key | `PULocationID` set to a zone number that is not in the lookup table |
| broken_condition | a tip put on a cash trip |
| time_order | pickup and dropoff times swapped |

## Result

target rows: 1,218,732 (+2,437 appended copies), seed 20261224, 2,437 errors per kind

| planted error | rule type meant to catch it | planted rows | found | recall |
|---|---|---:|---:|---:|
| missing | not_null | 2,437 | 2,437 | 100.0% |
| duplicate_key | unique | 4,874 | 4,874 | 100.0% |
| duplicate_row | duplicate_rows | 2,437 | 2,437 | 100.0% |
| bad_category | accepted_values | 2,437 | 2,437 | 100.0% |
| range_gross | range | 2,437 | 2,437 | 100.0% |
| range_subtle | range | 2,437 | 0 | 0.0% |
| bad_format | regex | 2,437 | 2,437 | 100.0% |
| wrong_type | type | 2,437 | 2,437 | 100.0% |
| orphan_key | foreign_key | 2,437 | 2,437 | 100.0% |
| broken_condition | conditional | 2,437 | 2,437 | 100.0% |
| time_order | sql | 2,437 | 2,437 | 100.0% |

| rule type | rules | rows flagged | carry a planted error | precision | flagged on the untouched target |
|---|---:|---:|---:|---:|---:|
| accepted_values | 7 | 2,437 | 2,437 | 100.0% | 0 |
| conditional | 1 | 2,437 | 2,437 | 100.0% | 0 |
| duplicate_rows | 1 | 2,437 | 2,437 | 100.0% | 0 |
| foreign_key | 1 | 2,437 | 2,437 | 100.0% | 0 |
| not_null | 21 | 2,437 | 2,437 | 100.0% | 0 |
| range | 12 | 7,320 | 7,311 | 99.9% | 9 |
| regex | 1 | 2,437 | 2,437 | 100.0% | 0 |
| sql | 1 | 2,437 | 2,437 | 100.0% | 0 |
| type | 20 | 4,874 | 4,874 | 100.0% | 0 |
| unique | 2 | 9,748 | 9,748 | 100.0% | 0 |

**Recall** is the share of planted rows that the rule type meant to catch
them did flag. **Precision** is the share of the rows a rule type flagged
that carry any planted error.

## Reading the result honestly

* Ten of the eleven kinds were found completely. That is what should happen:
  each of those errors breaks a rule exactly, and a rule is a SQL query, not
  a guess. This test mostly proves that the generated SQL is right (including
  the edges: empty cells, text in a number column, a key that appears twice).
  It is not evidence of cleverness.
* **`range_subtle` was found 0 times out of 2,437.** A distance that is three
  times too large but still a normal-looking distance passes every rule in
  the file. A rule checker only finds errors that someone wrote a rule for.
  Catching this kind needs a cross-column rule (for example distance against
  trip time, as an `sql` rule) or a statistical outlier model, which rowcheck
  does not have.
* **9 rows were flagged that had no planted error**, all by suggested `range`
  rules, and the same 9 are flagged in the untouched target. The suggested
  range is "the smallest and largest value seen in the reference half", so a
  real value in the other half that falls just outside it gets flagged
  (`trip_id` 1 and 2,685,631, the first and last ids; five `extra` values
  around 20; two `mta_tax` values of 4.75). That is why `suggest` marks range
  rules as low confidence and why suggested rules need a human to review
  them before they go into a pipeline.
* The `type` row shows 4,874 flagged rows for 2,437 planted `wrong_type`
  errors. The other 2,437 are the `bad_format` rows: a pickup time written
  the American way also fails the "this column is a datetime" rule. They are
  planted errors, so precision is still 100%.
* The clean data here is "real rows that pass my filter". The filter and the
  rules were written by the same person, so the low false-alarm count is
  partly by construction. A fairer test would use errors labelled by someone
  else.

## Table-level rules

Two rule types look at the whole table, so they cannot be scored per row.
They were tried separately on the same target half:

| Change made to the target | `row_count` (bounds suggested from the reference: 609,365 to 2,437,462) | `freshness` (newest pickup at most 3 days old) |
|---|---|---|
| none, checked as of 2 Oct 2026 | pass | pass |
| file cut off after 400,000 rows, checked as of 2 Oct 2026 | **fail** (400,000 rows) | **fail** (newest pickup is 17 Sep) |
| none, checked as of 20 Oct 2026 | pass | **fail** (newest pickup is 30 Sep) |

Three cases is a demonstration, not a measurement.

## Reproduce

```bash
python scripts/planted_errors.py prepare data/yellow_tripdata_2026-09.csv work/
python scripts/planted_errors.py plant work/ examples/taxi_zone_lookup.csv
python scripts/planted_errors.py score work/
```
