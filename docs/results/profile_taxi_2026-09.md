# Profile of data/yellow\_tripdata\_2026-09.csv

3,876,044 rows, 21 columns, 421.0 MB, utf-8, comma-separated, line ends LF


| # | column | type | missing | distinct | min | median | max | notes |
|---|---|---|---|---|---|---|---|---|
| 1 | VendorID | integer | 0% | 4 (exact) | 1 | 2 | 7 |  |
| 2 | tpep\_pickup\_datetime | datetime | 0% | ~1,792,822 (HyperLogLog, typical error 0.8%) | 2009-01-01 09:32:44.000000 |  | 2026-10-07 07:40:40.000000 |  |
| 3 | tpep\_dropoff\_datetime | datetime | 0% | ~1,795,426 (HyperLogLog, typical error 0.8%) | 2009-01-01 10:22:44.000000 |  | 2026-10-07 07:59:16.000000 |  |
| 4 | passenger\_count | integer | 30.71% | 8 (exact) | 0 | 1 | 8 |  |
| 5 | trip\_distance | float | 0% | 5,206 (exact) | 0 | 1.96 | 2.326e+05 |  |
| 6 | RatecodeID | integer | 30.71% | 6 (exact) | 1 | 1 | 99 |  |
| 7 | store\_and\_fwd\_flag | boolean | 30.71% | 2 (exact) |  |  |  |  |
| 8 | PULocationID | integer | 0% | 261 (exact) | 1 | 161 | 265 |  |
| 9 | DOLocationID | integer | 0% | 261 (exact) | 1 | 162 | 265 |  |
| 10 | payment\_type | integer | 0% | 6 (exact) | 0 | 1 | 5 |  |
| 11 | fare\_amount | float | 0% | ~13,471 (HyperLogLog, typical error 0.8%) | -1,800 | 17.64 | 1e+04 |  |
| 12 | extra | float | 0% | 215 (exact) | -7.5 | 0 | 42.43 |  |
| 13 | mta\_tax | float | 0% | 9 (exact) | -0.5 | 0.5 | 11.5 |  |
| 14 | tip\_amount | float | 0% | 4,579 (exact) | -94.1 | 2 | 220.3 |  |
| 15 | tolls\_amount | float | 0% | 1,196 (exact) | -80 | 0 | 180 |  |
| 16 | improvement\_surcharge | float | 0% | 4 (exact) | -1 | 1 | 1 |  |
| 17 | total\_amount | float | 0% | ~20,940 (HyperLogLog, typical error 0.8%) | -1,801 | 25.28 | 1e+04 |  |
| 18 | congestion\_surcharge | float | 30.71% | 5 (exact) | -2.5 | 2.5 | 2.75 |  |
| 19 | Airport\_fee | integer | 30.71% | 8 (exact) | -2 | 0 | 27 |  |
| 20 | cbd\_congestion\_fee | float | 0% | 3 (exact) | -0.75 | 0.75 | 0.75 |  |
| 21 | request\_source | string | 69.30% | 6 (exact) |  |  |  |  |
