# What the checks found in real public data

Run on 24 Dec 2026 with rowcheck 0.1.0 (Python 3.12.16, SQLite 3.55.0, macOS
26.6, Apple M5). Sources, sizes and licences are in
[DATASETS.md](DATASETS.md).

These are **observations about the files as published**, not accusations. A
"failing row" means "a row that does not match the rule I wrote". Several of
them have ordinary explanations (a refund is a negative fare), and both NYC
publishers say plainly that the data is provided as collected and may change.

## How each number was double-checked

Every count in the tables below was produced twice, by two loaders that share
no code:

1. **rowcheck**: its own CSV reader loads the file into a temporary SQLite
   database (numbers become numbers, empty cells become `NULL`) and runs the
   rule's generated SQL.
2. **By hand**: the `sqlite3` command line tool (3.51.0) imports the same CSV
   with `.import --csv`, which stores every cell as text, and I ran the query
   shown, written separately with explicit `CAST`s.

The two counts agreed on every line. (For the survey and the CO2 file the
first number comes from `rowcheck profile` instead of a rule.)

## NYC yellow taxi trips, September 2026 (3,876,044 rows)

Rules: [`examples/taxi_rules.toml`](../../examples/taxi_rules.toml). Full
report: [check_taxi_2026-09.md](check_taxi_2026-09.md). Profile:
[profile_taxi_2026-09.md](profile_taxi_2026-09.md).

| # | Observation | Rows | rowcheck rule type |
|---|---|---:|---|
| T1 | Pickup time outside September 2026 (earliest 2009-01-01 09:32:44, latest 2026-10-07 07:40:40) | 22 | range (text dates) |
| T2 | Trip distance above 200 miles (largest 232,644.8 miles) | 62 | range |
| T3 | Negative fare (lowest -1,800.00) | 14,190 | range, severity warn |
| T4 | Dropoff before pickup | 0 | sql |
| T5 | `passenger_count` empty. The same rows have empty `RatecodeID`, `store_and_fwd_flag`, `congestion_surcharge` and `Airport_fee`, and all of them have `payment_type = 0` | 1,190,413 (30.71%) | not_null, severity warn |
| T6 | Zero distance with a fare above 10 dollars | 128,160 | sql, severity warn |
| T7 | `RatecodeID` 99 (not one of the six rate codes) | 96,707 | accepted_values, severity warn |
| T8 | Pickup zone missing from the zone lookup table | 0 | foreign_key |
| T9 | Rows that share vendor, pickup time, dropoff time, both zones and total amount with another row | 50,698 | unique (composite) |
| T10 | Rows that are identical in every column to another row | 0 | duplicate_rows |
| T11 | Card payment with a negative tip | 188 | conditional |

Notes:

* T5 is the most useful one for an analyst: nearly a third of the month has
  no passenger count, and the gap is not random. It is exactly the rows with
  `payment_type = 0`. An average of `passenger_count` over this file silently
  describes only the other 69% of trips.
* T3: the profile shows that negative fares come with negative surcharges
  (`mta_tax = -0.5` on 13,824 rows, `improvement_surcharge = -1` on 14,460),
  which looks like reversal records. They are still rows that a sum of
  `fare_amount` would count.
* T9 and T10 together: no row is repeated in full, but 50,698 rows share
  what looks like a natural key. Whether that is a problem depends on what a
  row is meant to be.
* The profile also showed `mta_tax` values of 4.75, 4 and 11.5 on a handful
  of rows and an `Airport_fee` of 27; I did not write rules for those.

The hand-written SQL (run with `sqlite3 verify.db`; every column is text):

```sql
-- T1
SELECT COUNT(*), MIN(tpep_pickup_datetime), MAX(tpep_pickup_datetime)
FROM trips
WHERE tpep_pickup_datetime < '2026-09-01' OR tpep_pickup_datetime >= '2026-10-01';
-- 22 | 2009-01-01 09:32:44.000000 | 2026-10-07 07:40:40.000000

-- T2
SELECT COUNT(*), MAX(CAST(trip_distance AS REAL))
FROM trips WHERE CAST(trip_distance AS REAL) > 200;
-- 62 | 232644.8

-- T3
SELECT COUNT(*), MIN(CAST(fare_amount AS REAL))
FROM trips WHERE CAST(fare_amount AS REAL) < 0;
-- 14190 | -1800.0

-- T4
SELECT COUNT(*) FROM trips WHERE tpep_dropoff_datetime < tpep_pickup_datetime;
-- 0

-- T5
SELECT payment_type, COUNT(*) AS n,
       SUM(passenger_count = '') AS no_passenger_count,
       SUM(RatecodeID = '') AS no_ratecode
FROM trips GROUP BY payment_type ORDER BY payment_type;
-- 0 | 1190413 | 1190413 | 1190413
-- 1 | 2332127 | 0 | 0
-- 2 |  321102 | 0 | 0
-- 3 |   10509 | 0 | 0
-- 4 |   21891 | 0 | 0
-- 5 |       2 | 0 | 0

-- T6
SELECT COUNT(*) FROM trips
WHERE CAST(trip_distance AS REAL) = 0 AND CAST(fare_amount AS REAL) > 10;
-- 128160

-- T7
SELECT COUNT(*) FROM trips WHERE RatecodeID = '99';
-- 96707

-- T8: anti-join against the lookup table
SELECT COUNT(*)
FROM trips AS c LEFT JOIN zones AS p ON c.PULocationID = p.LocationID
WHERE p.LocationID IS NULL;
-- 0

-- T9: window function over the candidate key
SELECT COUNT(*) FROM (
  SELECT COUNT(*) OVER (PARTITION BY VendorID, tpep_pickup_datetime, tpep_dropoff_datetime,
                                     PULocationID, DOLocationID, total_amount) AS copies
  FROM trips
) WHERE copies > 1;
-- 50698

-- T10
SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM trips)) FROM trips;
-- 0

-- T11
SELECT COUNT(*) FROM trips WHERE payment_type = '1' AND CAST(tip_amount AS REAL) < 0;
-- 188
```

What rowcheck ran for the same checks is in
[check_taxi_2026-09.md](check_taxi_2026-09.md). For example T9 is

```sql
SELECT *
FROM (
  SELECT rowid AS "_row", *, COUNT(*) OVER (PARTITION BY "VendorID", "tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID", "total_amount") AS "_copies"
  FROM "trips"
  WHERE "VendorID" IS NOT NULL OR "tpep_pickup_datetime" IS NOT NULL OR ...
)
WHERE "_copies" > 1
```

## NYC Motor Vehicle Collisions (2,314,710 rows, 1 July 2012 to 20 Dec 2026)

Rules: [collisions_rules.toml](collisions_rules.toml). Profile:
[profile_collisions.md](profile_collisions.md).

| # | Observation | Rows | rowcheck rule type |
|---|---|---:|---|
| C1 | `collision_id` repeated | 0 | unique |
| C2 | Longitude below -180 (lowest -201.36) | 106 | range |
| C3 | Latitude and longitude both exactly 0 | 8,702 | sql |
| C4 | `number_of_persons_injured` differs from pedestrians + cyclists + motorists injured | 15,561 | sql |
| C5 | A borough is given but the zip code is empty | 27,006 | conditional |
| C6 | `number_of_persons_injured` empty | 18 | not_null |
| C7 | Vehicle types written in more than one way when upper/lower case and outer spaces are ignored (for example `Sedan` 661,109 rows, `SEDAN` 10, `sedan` 3) | 373 vehicle types | sql |
| C8 | `borough` present but not one of the five boroughs | 0 | accepted_values |
| C9 | `crash_time` not in `HH:MM` form | 0 | regex |

Also from the profile, not turned into rules:

* `borough` is empty on 675,238 rows (29.2%).
* The contributing factor appears as both `Illness` (2,158 rows) and `Illnes`
  (2,040 rows), and as both `Drugs (illegal)` (971) and `Drugs (Illegal)`
  (419). The profiler reports the second pair, which differs only by case.
  The first pair is a spelling difference, which it does not detect.
* Two of the 32-character hexadecimal collision IDs consist of digits around
  a single `e` (the shape of `12e3456`), so they read as numbers in scientific
  notation. A spreadsheet would show those two IDs as numbers. rowcheck keeps
  them as text, because it only converts a cell with an exponent to a number
  if the cell also has a decimal point.

```sql
-- C1
SELECT COUNT(*), COUNT(DISTINCT collision_id) FROM collisions;
-- 2314710 | 2314710

-- C2
SELECT COUNT(*), MIN(CAST(longitude AS REAL)) FROM collisions
WHERE longitude <> '' AND (CAST(longitude AS REAL) < -180 OR CAST(longitude AS REAL) > 180);
-- 106 | -201.35999

-- C3
SELECT COUNT(*) FROM collisions
WHERE latitude <> '' AND CAST(latitude AS REAL) = 0 AND CAST(longitude AS REAL) = 0;
-- 8702

-- C4
SELECT COUNT(*) FROM collisions
WHERE number_of_persons_injured <> ''
  AND CAST(number_of_persons_injured AS INTEGER) <>
      CAST(number_of_pedestrians_injured AS INTEGER)
    + CAST(number_of_cyclist_injured AS INTEGER)
    + CAST(number_of_motorist_injured AS INTEGER);
-- 15561

-- C5
SELECT SUM(borough <> '' AND zip_code = '') FROM collisions;
-- 27006

-- C6
SELECT SUM(number_of_persons_injured = '') FROM collisions;
-- 18

-- C7
SELECT COUNT(*) FROM (
  SELECT 1 FROM collisions WHERE vehicle_type_code1 <> ''
  GROUP BY LOWER(TRIM(vehicle_type_code1))
  HAVING COUNT(DISTINCT vehicle_type_code1) > 1
);
-- 373
SELECT vehicle_type_code1, COUNT(*) FROM collisions
WHERE LOWER(TRIM(vehicle_type_code1)) = 'sedan' GROUP BY 1 ORDER BY 2 DESC;
-- Sedan | 661109
-- SEDAN | 10
-- sedan | 3

-- the two IDs that read as numbers
SELECT COUNT(*) FROM collisions
WHERE collision_id GLOB '[0-9]*e[0-9]*' AND collision_id NOT GLOB '*[a-df-z]*'
  AND collision_id NOT GLOB '*e*e*';
-- 2
```

## Stack Overflow Developer Survey 2023 (89,184 rows, 84 columns)

Profile only (no rule file).

| # | Observation | Count |
|---|---|---:|
| S1 | Missing answers are written as the word `NA` (for example `RemoteWork`: 15,374 `NA`, 0 empty cells). A loader that only treats empty cells as missing would see almost no missing data. | 80 of 84 columns contain `NA` |
| S2 | Ten columns use *both* `NA` and empty cells (for example `OpSysProfessional use`: 2,008 `NA` and 8,589 empty) | 10 columns |
| S3 | `YearsCode` is a number in most rows and text in the rest (`Less than 1 year` 968, `More than 50 years` 353) | 1,321 rows |
| S4 | `CompTotal` (total compensation as typed by the respondent) has a largest value of 5 x 10^46 and 114 values above one billion | 114 rows |
| S5 | `ResponseId` repeated | 0 |

```sql
SELECT COUNT(*) FROM survey WHERE RemoteWork = 'NA';                 -- 15374
SELECT SUM("OpSysProfessional use" = ''), SUM("OpSysProfessional use" = 'NA')
FROM survey;                                                         -- 8589 | 2008
SELECT YearsCode, COUNT(*) FROM survey
WHERE YearsCode GLOB '*[^0-9]*' GROUP BY 1 ORDER BY 2 DESC;
-- NA | 1749,  Less than 1 year | 968,  More than 50 years | 353
SELECT MAX(CAST(CompTotal AS REAL)), SUM(CAST(CompTotal AS REAL) > 1e9)
FROM survey WHERE CompTotal <> 'NA';                                 -- 5.0e+46 | 114
SELECT COUNT(*), COUNT(DISTINCT ResponseId) FROM survey;             -- 89184 | 89184
```

## Our World in Data CO2 (56,269 rows, 79 columns, years 1750 to 2025)

This file came out clean on the checks I tried. I include it because a
checker should also be able to say "nothing found".

| # | Observation | Count |
|---|---|---:|
| O1 | `(country, year)` pairs that occur more than once | 0 |
| O2 | Negative `co2` values | 0 |
| O3 | Rows without an `iso_code` (36 names) | 7,963 |
| O4 | `co2` empty | 26,050 (46.3%) |

```sql
SELECT COUNT(*) FROM (SELECT 1 FROM co2 GROUP BY country, year HAVING COUNT(*) > 1);  -- 0
SELECT COUNT(*) FROM co2 WHERE co2 <> '' AND CAST(co2 AS REAL) < 0;                   -- 0
SELECT COUNT(*), COUNT(DISTINCT country) FROM co2 WHERE iso_code = '';                -- 7963 | 36
SELECT SUM(co2 = '') FROM co2;                                                        -- 26050
```
