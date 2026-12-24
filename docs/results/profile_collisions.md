# Profile of data/collisions.csv

2,314,710 rows, 29 columns, 604.0 MB, utf-8, comma-separated, line ends LF


| # | column | type | missing | distinct | min | median | max | notes |
|---|---|---|---|---|---|---|---|---|
| 1 | crash\_date | datetime | 0% | 5,286 (exact) | 2012-07-01T00:00:00.000 |  | 2026-12-20T00:00:00.000 |  |
| 2 | crash\_time | string | 0% | 1,440 (exact) |  |  |  |  |
| 3 | borough | string | 29.17% | 5 (exact) |  |  |  |  |
| 4 | zip\_code | integer | 30.34% | 236 (exact) | 10,000 | 11,207 | 12,345 |  |
| 5 | latitude | float | 10.40% | ~132,674 (HyperLogLog, typical error 0.8%) | 0 | 40.86 | 43.34 |  |
| 6 | longitude | float | 10.40% | ~101,947 (HyperLogLog, typical error 0.8%) | -201.4 | -74.45 | 0 |  |
| 7 | location | string | 10.40% | ~361,973 (HyperLogLog, typical error 0.8%) |  |  |  | 2,073,869 values have leading or trailing spaces |
| 8 | on\_street\_name | string | 22.19% | ~18,042 (HyperLogLog, typical error 0.8%) | 12 | 125 | 2,430 | missing values are written as words: 'n/a' (1) |
| 9 | off\_street\_name | string | 81.80% | ~252,446 (HyperLogLog, typical error 0.8%) | 109 | 109 | 109 |  |
| 10 | cross\_street\_name | string | 38.51% | ~19,193 (HyperLogLog, typical error 0.8%) | 0 | 13.87 | 2,475 | missing values are written as words: 'null' (176) |
| 11 | number\_of\_persons\_injured | integer | <0.01% | 32 (exact) | 0 | 0 | 43 |  |
| 12 | number\_of\_persons\_killed | integer | <0.01% | 7 (exact) | 0 | 0 | 8 |  |
| 13 | number\_of\_pedestrians\_injured | integer | 0% | 15 (exact) | 0 | 0 | 27 |  |
| 14 | number\_of\_pedestrians\_killed | integer | 0% | 6 (exact) | 0 | 0 | 6 |  |
| 15 | number\_of\_cyclist\_injured | integer | 0% | 5 (exact) | 0 | 0 | 4 |  |
| 16 | number\_of\_cyclist\_killed | integer | 0% | 3 (exact) | 0 | 0 | 2 |  |
| 17 | number\_of\_motorist\_injured | integer | 0% | 31 (exact) | 0 | 0 | 43 |  |
| 18 | number\_of\_motorist\_killed | integer | 0% | 6 (exact) | 0 | 0 | 5 |  |
| 19 | contributing\_factor\_vehicle\_1 | string | 0.36% | 70 (exact) | 1 | 80 | 80 | 2 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Drugs (illegal)' / 'Drugs (Illegal)') |
| 20 | contributing\_factor\_vehicle\_2 | string | 16.25% | 70 (exact) | 1 | 80 | 80 | 2 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Drugs (Illegal)' / 'Drugs (illegal)') |
| 21 | contributing\_factor\_vehicle\_3 | string | 92.73% | 62 (exact) | 1 | 80 | 80 | 1 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Drugs (illegal)' / 'Drugs (Illegal)') |
| 22 | contributing\_factor\_vehicle\_4 | string | 98.33% | 50 (exact) |  |  |  | 1 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Drugs (illegal)' / 'Drugs (Illegal)') |
| 23 | contributing\_factor\_vehicle\_5 | string | 99.54% | 41 (exact) |  |  |  |  |
| 24 | collision\_id | string | 0% | ~2,335,449 (HyperLogLog, typical error 0.8%) | 85,478,462,708,449,018,773,416,825,585,664.00 | 85,478,462,708,449,018,773,416,825,585,664.00 | 85,478,462,708,449,018,773,416,825,585,664.00 | 2 values are inf or nan |
| 25 | vehicle\_type\_code1 | string | 0.78% | 1,985 (exact) | 0 | 985 | 7,532,433 | missing values are written as words: 'N/A' (9), 'n/a' (2), 'NA' (1); 371 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Sedan' / 'SEDAN' / 'sedan') |
| 26 | vehicle\_type\_code2 | string | 20.69% | 2,221 (exact) | 0 | 2 | 72,000 | missing values are written as words: 'N/A' (32), 'NA' (14), 'n/a' (5); 412 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Sedan' / 'SEDAN' / 'sedan') |
| 27 | vehicle\_type\_code\_3 | string | 93.04% | 334 (exact) |  |  |  | missing values are written as words: 'NA' (2), 'n/a' (1); 49 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Pick-up Truck' / 'PICK-UP TRUCK') |
| 28 | vehicle\_type\_code\_4 | string | 98.40% | 131 (exact) |  |  |  | 16 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Sedan' / 'SEDAN') |
| 29 | vehicle\_type\_code\_5 | string | 99.56% | 86 (exact) |  |  |  | 11 values appear in more than one spelling that differs only by upper/lower case or spaces (for example 'Pick-up Truck' / 'PICK-UP TRUCK') |
