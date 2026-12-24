# rowcheck report

**FAILED: 20 rules, 12 passed, 4 failed, 4 warnings, 0 could not run**

| status | rule | type | table | failing rows | detail |
|---|---|---|---|---|---|
| pass | has rows | row_count | trips | 0 | ok |
| pass | pickup time present | not_null | trips | 0 | 0 of 3,876,044 rows fail |
| pass | pickup time is a real date and time | type | trips | 0 | 0 of 3,876,044 rows fail |
| fail | pickup is in the file's month | range | trips | 22 | 22 of 3,876,044 rows fail (0.0006%) |
| pass | data is fresh | freshness | trips | 0 | ok |
| pass | vendor is a known code | accepted_values | trips | 0 | 0 of 3,876,044 rows fail |
| pass | payment type is a known code | accepted_values | trips | 0 | 0 of 3,876,044 rows fail |
| pass | store-and-forward flag is Y or N | regex | trips | 0 | 0 of 3,876,044 rows fail |
| fail | trip distance is plausible | range | trips | 62 | 62 of 3,876,044 rows fail (0.0016%) |
| warn | fare is not negative | range | trips | 14,190 | 14,190 of 3,876,044 rows fail (0.3661%) |
| pass | passenger count is 0 to 9 | range | trips | 0 | 0 of 3,876,044 rows fail |
| warn | passenger count present | not_null | trips | 1,190,413 | 1,190,413 of 3,876,044 rows fail (30.7121%) |
| warn | rate code is a known code | accepted_values | trips | 96,707 | 96,707 of 3,876,044 rows fail (2.4950%) |
| pass | pickup zone exists | foreign_key | trips | 0 | 0 of 3,876,044 rows fail |
| pass | dropoff zone exists | foreign_key | trips | 0 | 0 of 3,876,044 rows fail |
| fail | same cab, same pickup second, once | unique | trips | 50,698 | 50,698 of 3,876,044 rows fail (1.3080%) |
| pass | no repeated rows | duplicate_rows | trips | 0 | 0 of 3,876,044 rows fail |
| fail | card payments have a tip of zero or more | conditional | trips | 188 | 188 of 3,876,044 rows fail (0.0049%) |
| pass | dropoff is not before pickup | sql | trips | 0 | 0 of 3,876,044 rows fail |
| warn | trips with a fare but no distance | sql | trips | 128,160 | 128,160 failing rows |

## fail: pickup is in the file's month

22 of 3,876,044 rows fail (0.0006%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "tpep_pickup_datetime" IS NOT NULL
  AND (typeof("tpep_pickup_datetime") <> 'text' OR "tpep_pickup_datetime" < ? OR "tpep_pickup_datetime" > ?)
```
Parameters: `\['2026-09-01 00:00:00', '2026-09-30 23:59:59.999999'\]`

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 36 | 2 | 2026-08-31 23:59:32.000000 | 2026-09-01 01:21:33.000000 | 1 | 45.67 | 4 | N | 132 | 265 | 1 | 236.1 | 1 | 0 | 25 | 22.25 | 1 | 288.1 | 0 | 2 | 0.75 | NULL |
| 797 | 2 | 2026-08-31 23:46:38.000000 | 2026-08-31 23:56:16.000000 | 1 | 1.31 | 1 | N | 170 | 48 | 2 | 10.7 | 1 | 0.5 | 0 | 0 | 1 | 16.45 | 2.5 | 0 | 0.75 | NULL |
| 2062603 | 2 | 2009-01-01 09:32:44.000000 | 2009-01-01 10:22:44.000000 | 1 | 17.32 | 1 | N | 138 | 163 | 1 | 70.9 | 0 | 0.5 | 16.62 | 7.46 | 1 | 99.73 | 2.5 | 0 | 0.75 | NULL |
| 2130343 | 2 | 2026-10-02 13:39:11.000000 | 2026-10-02 20:55:22.000000 | 2 | 1.78 | 1 | N | 234 | 161 | 2 | 14.2 | 1 | 0.5 | 0 | 0 | 1 | 19.95 | 2.5 | 0 | 0.75 | NULL |
| 2130344 | 2 | 2026-10-03 21:03:33.000000 | 2026-10-03 21:31:22.000000 | 3 | 4.97 | 1 | N | 161 | 166 | 1 | 28.2 | 1 | 0.5 | 6.79 | 0 | 1 | 40.74 | 2.5 | 0 | 0.75 | NULL |

## fail: trip distance is plausible

62 of 3,876,044 rows fail (0.0016%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "trip_distance" IS NOT NULL
  AND (typeof("trip_distance") NOT IN ('integer', 'real') OR "trip_distance" < ? OR "trip_distance" > ?)
```
Parameters: `\[0, 200\]`

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 192933 | 2 | 2026-09-03 12:32:56.000000 | 2026-09-03 17:37:25.000000 | 4 | 221.24 | 5 | N | 163 | 265 | 2 | 600 | 0 | 0 | 0 | 3.42 | 1 | 605.17 | 0 | 0 | 0.75 | NULL |
| 201809 | 2 | 2026-09-03 14:46:56.000000 | 2026-09-03 20:13:28.000000 | 1 | 220.06 | 5 | N | 264 | 265 | 2 | 450 | 0 | 0 | 0 | 14.79 | 1 | 466.54 | 0 | 0 | 0.75 | NULL |
| 588544 | 2 | 2026-09-08 17:09:58.000000 | 2026-09-08 21:36:28.000000 | 2 | 223.36 | 5 | N | 163 | 265 | 2 | -800 | 0 | 0 | 0 | -53 | -1 | -854.75 | 0 | 0 | -0.75 | NULL |
| 588545 | 2 | 2026-09-08 17:09:58.000000 | 2026-09-08 21:36:28.000000 | 2 | 223.36 | 5 | N | 163 | 265 | 2 | 800 | 0 | 0 | 0 | 53 | 1 | 854.75 | 0 | 0 | 0.75 | NULL |
| 1288061 | 2 | 2026-09-15 23:34:34.000000 | 2026-09-16 03:45:10.000000 | 1 | 215.76 | 5 | N | 132 | 265 | 2 | 850 | 0 | 0 | 0 | 0 | 1 | 851 | 0 | 0 | 0 | NULL |

## warn: fare is not negative

14,190 of 3,876,044 rows fail (0.3661%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "fare_amount" IS NOT NULL
  AND (typeof("fare_amount") NOT IN ('integer', 'real') OR "fare_amount" < ?)
```
Parameters: `\[0\]`

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 241 | 2 | 2026-09-01 00:40:18.000000 | 2026-09-01 00:46:54.000000 | 1 | 0.93 | 1 | N | 186 | 161 | 4 | -7.9 | -1 | -0.5 | 0 | 0 | -1 | -13.65 | -2.5 | 0 | -0.75 | NULL |
| 322 | 2 | 2026-09-01 00:34:58.000000 | 2026-09-01 00:36:07.000000 | 1 | 0.04 | 1 | N | 229 | 229 | 4 | -3.7 | -1 | -0.5 | 0 | 0 | -1 | -9.45 | -2.5 | 0 | -0.75 | NULL |
| 340 | 2 | 2026-09-01 00:52:01.000000 | 2026-09-01 00:55:31.000000 | 1 | 0.72 | 1 | N | 230 | 163 | 4 | -5.8 | -1 | -0.5 | 0 | 0 | -1 | -11.55 | -2.5 | 0 | -0.75 | NULL |
| 420 | 2 | 2026-09-01 00:53:24.000000 | 2026-09-01 01:13:54.000000 | 1 | 1.97 | 1 | N | 48 | 137 | 4 | -18.4 | -1 | -0.5 | 0 | 0 | -1 | -24.15 | -2.5 | 0 | -0.75 | NULL |
| 533 | 2 | 2026-09-01 00:29:40.000000 | 2026-09-01 00:45:12.000000 | 1 | 1.04 | 1 | N | 41 | 74 | 3 | -14.2 | -1 | -0.5 | 0 | 0 | -1 | -16.7 | 0 | 0 | 0 | NULL |

## warn: passenger count present

1,190,413 of 3,876,044 rows fail (30.7121%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "passenger_count" IS NULL OR TRIM("passenger_count") = ''
```

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2685632 | 2 | 2026-09-01 00:23:04.000000 | 2026-09-01 00:56:36.000000 | NULL | 16.88 | NULL | NULL | 33 | 241 | 0 | 64.01 | 0 | 0.5 | 0 | 0 | 1 | 68.01 | NULL | NULL | 0 | HV0005 |
| 2685633 | 2 | 2026-09-01 00:22:15.000000 | 2026-09-01 00:28:35.000000 | NULL | 0.81 | NULL | NULL | 173 | 56 | 0 | 7.56 | 0 | 0.5 | 0 | 0 | 1 | 9.06 | NULL | NULL | 0 | HV0005 |
| 2685634 | 2 | 2026-09-01 00:41:35.000000 | 2026-09-01 00:45:49.000000 | NULL | 0.8 | NULL | NULL | 16 | 9 | 0 | 8.31 | 0 | 0.5 | 0 | 0 | 1 | 9.81 | NULL | NULL | 0 | HV0003 |
| 2685635 | 2 | 2026-09-01 00:01:28.000000 | 2026-09-01 00:12:15.000000 | NULL | 1.43 | NULL | NULL | 82 | 70 | 0 | 17.47 | 0 | 0.5 | 0 | 0 | 1 | 18.97 | NULL | NULL | 0 | HV0005 |
| 2685636 | 2 | 2026-09-01 00:10:41.000000 | 2026-09-01 00:27:21.000000 | NULL | 2.77 | NULL | NULL | 186 | 79 | 0 | 20.17 | 0 | 0.5 | 0 | 0 | 1 | 24.92 | NULL | NULL | 0.75 | HV0005 |

## warn: rate code is a known code

96,707 of 3,876,044 rows fail (2.4950%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE "RatecodeID" IS NOT NULL AND "RatecodeID" NOT IN (?, ?, ?, ?, ?, ?)
```
Parameters: `\[1, 2, 3, 4, 5, 6\]`

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 26 | 1 | 2026-09-01 00:07:58.000000 | 2026-09-01 00:13:37.000000 | 1 | 1 | 99 | N | 140 | 229 | 1 | 7.95 | 3.25 | 0.5 | 0 | 0 | 1 | 12.7 | 2.5 | 0 | 0.75 | NULL |
| 34 | 1 | 2026-09-01 00:52:17.000000 | 2026-09-01 00:57:28.000000 | 1 | 1 | 99 | N | 134 | 197 | 1 | 6.59 | 0 | 0.5 | 0 | 0 | 1 | 8.09 | 0 | 0 | 0 | NULL |
| 44 | 1 | 2026-09-01 00:58:35.000000 | 2026-09-01 01:09:30.000000 | 1 | 1.3 | 99 | N | 164 | 48 | 1 | 9.78 | 3.25 | 0.5 | 0 | 0 | 1 | 14.53 | 2.5 | 0 | 0.75 | NULL |
| 62 | 1 | 2026-09-01 00:01:45.000000 | 2026-09-01 00:17:51.000000 | 1 | 3 | 99 | N | 233 | 232 | 1 | 15.71 | 3.25 | 0.5 | 0 | 0 | 1 | 20.46 | 2.5 | 0 | 0.75 | NULL |
| 64 | 1 | 2026-09-01 00:33:39.000000 | 2026-09-01 00:53:57.000000 | 1 | 4.4 | 99 | N | 186 | 41 | 1 | 22.81 | 3.25 | 0.5 | 0 | 0 | 1 | 27.56 | 2.5 | 0 | 0.75 | NULL |

## fail: same cab, same pickup second, once

50,698 of 3,876,044 rows fail (1.3080%)

```sql
SELECT *
FROM (
  SELECT rowid AS "_row", *, COUNT(*) OVER (PARTITION BY "VendorID", "tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID", "total_amount") AS "_copies"
  FROM "trips"
  WHERE "VendorID" IS NOT NULL OR "tpep_pickup_datetime" IS NOT NULL OR "tpep_dropoff_datetime" IS NOT NULL OR "PULocationID" IS NOT NULL OR "DOLocationID" IS NOT NULL OR "total_amount" IS NOT NULL
)
WHERE "_copies" > 1
```

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source | \_copies |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 232 | 1 | 2026-09-01 00:08:22.000000 | 2026-09-01 00:31:22.000000 | 1 | 12.1 | 1 | N | 138 | 87 | 1 | 45.7 | 11.25 | 0.5 | 11.69 | 0 | 1 | 70.14 | 2.5 | 2 | 0.75 | NULL | 2 |
| 2685788 | 1 | 2026-09-01 00:08:22.000000 | 2026-09-01 00:31:22.000000 | NULL | 12.1 | NULL | NULL | 138 | 87 | 0 | 45.7 | 8 | 0.5 | 11.69 | 0 | 1 | 70.14 | NULL | NULL | 0.75 | A | 2 |
| 121 | 1 | 2026-09-01 00:36:33.000000 | 2026-09-01 00:43:54.000000 | 1 | 1.7 | 99 | N | 237 | 164 | 1 | 12.24 | 3.25 | 0.5 | 0 | 0 | 1 | 16.99 | 2.5 | 0 | 0.75 | NULL | 2 |
| 2685703 | 1 | 2026-09-01 00:36:33.000000 | 2026-09-01 00:43:54.000000 | NULL | 1.7 | NULL | NULL | 237 | 164 | 0 | 12.24 | 0 | 0.5 | 0 | 0 | 1 | 16.99 | NULL | NULL | 0.75 | EH0004 | 2 |
| 600 | 1 | 2026-09-01 00:44:38.000000 | 2026-09-01 00:56:21.000000 | 1 | 3 | 99 | N | 137 | 112 | 1 | 17.38 | 3.25 | 0.5 | 0 | 7.46 | 1 | 29.59 | 2.5 | 0 | 0.75 | NULL | 2 |

## fail: card payments have a tip of zero or more

188 of 3,876,044 rows fail (0.0049%)

```sql
SELECT rowid AS "_row", *
FROM "trips"
WHERE ("payment_type" = ?)
  AND ("tip_amount" >= ?) IS NOT TRUE
```
Parameters: `\[1, 0\]`

| \_row | VendorID | tpep\_pickup\_datetime | tpep\_dropoff\_datetime | passenger\_count | trip\_distance | RatecodeID | store\_and\_fwd\_flag | PULocationID | DOLocationID | payment\_type | fare\_amount | extra | mta\_tax | tip\_amount | tolls\_amount | improvement\_surcharge | total\_amount | congestion\_surcharge | Airport\_fee | cbd\_congestion\_fee | request\_source |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 36091 | 2 | 2026-09-01 14:22:19.000000 | 2026-09-01 14:45:17.000000 | 2 | 1.56 | 1 | N | 162 | 48 | 1 | -19.1 | 0 | -0.5 | -80.1 | 0 | -1 | -103.95 | -2.5 | 0 | -0.75 | NULL |
| 45635 | 2 | 2026-09-01 16:53:23.000000 | 2026-09-01 16:53:34.000000 | 1 | 0 | 1 | N | 193 | 193 | 1 | -3 | -2.5 | -0.5 | -1.4 | 0 | -1 | -8.4 | 0 | 0 | 0 | NULL |
| 63903 | 2 | 2026-09-01 19:47:28.000000 | 2026-09-01 20:06:25.000000 | 1 | 6.66 | 1 | N | 132 | 38 | 1 | -27.5 | -2.5 | -0.5 | -5 | 0 | -1 | -38.5 | 0 | -2 | 0 | NULL |
| 76149 | 2 | 2026-09-01 21:19:53.000000 | 2026-09-01 21:58:35.000000 | 2 | 19.12 | 2 | N | 132 | 262 | 1 | -70 | 0 | -0.5 | -20.36 | -7.46 | -1 | -103.82 | -2.5 | -2 | 0 | NULL |
| 82833 | 2 | 2026-09-02 00:51:19.000000 | 2026-09-02 01:10:24.000000 | 1 | 9.47 | 1 | N | 138 | 215 | 1 | -38 | -6 | -0.5 | -47.52 | 0 | -1 | -95.02 | 0 | -2 | 0 | NULL |

## warn: trips with a fare but no distance

128,160 failing rows

```sql
SELECT rowid AS _row, trip_distance, fare_amount, total_amount
FROM trips
WHERE trip_distance = 0 AND fare_amount > 10
```

| \_row | trip\_distance | fare\_amount | total\_amount |
|---|---|---|---|
| 12 | 0 | 60.8 | 74.16 |
| 39 | 0 | 140 | 141 |
| 297 | 0 | 70 | 89.1 |
| 352 | 0 | 30 | 34.25 |
| 471 | 0 | 85 | 89.25 |
