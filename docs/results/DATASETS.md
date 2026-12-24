# Datasets used for the published results

All files were downloaded on 24 Dec 2026 into a `data/` folder that is not
committed (it is in `.gitignore`). Only two 2,000-row samples of the taxi
data and the 265-row zone lookup table are in the repository, under
`examples/`.

| Dataset | Publisher | Rows | Size as CSV | Licence / terms |
|---|---|---:|---:|---|
| Yellow taxi trip records, June to September 2026 (4 files) | NYC Taxi and Limousine Commission (TLC) | 3,837,248 + 3,530,109 + 3,336,716 + 3,876,044 | 437 + 401 + 380 + 441 MB | NYC open data (see note 1) |
| Taxi zone lookup | NYC TLC | 265 | 12 KB | same |
| Motor Vehicle Collisions - Crashes | NYC Police Department, via NYC Open Data | 2,314,710 | 633 MB | NYC open data (see note 1) |
| Stack Overflow Developer Survey 2023, `survey_results_public.csv` | Stack Overflow | 89,184 | 159 MB | Open Database License (ODbL) 1.0, stated in the README inside the zip |
| CO2 and greenhouse gas emissions, `owid-co2-data.csv` | Our World in Data | 56,269 | 15 MB | Creative Commons BY, stated in the repository README |

## Where they came from

```bash
# NYC TLC trip records (Parquet), page: https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
curl -O https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2026-06.parquet
curl -O https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2026-07.parquet
curl -O https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2026-08.parquet
curl -O https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2026-09.parquet
curl -O https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv
python scripts/parquet_to_csv.py yellow_tripdata_2026-09.parquet yellow_tripdata_2026-09.csv   # needs pyarrow

# NYC Motor Vehicle Collisions (dataset h9gi-nx95), through the open data API
curl -o collisions.csv 'https://data.cityofnewyork.us/resource/h9gi-nx95.csv?$limit=5000000&$order=collision_id'

# Stack Overflow survey (the zip holds the 2023 survey)
curl -L -o survey.zip 'https://cdn.stackoverflow.co/files/jo7n4k8s/production/49915bfd46d0902c3564fd9a06b509d08a20488c.zip/stack-overflow-developer-survey-2024.zip'

# Our World in Data CO2
curl -O https://raw.githubusercontent.com/owid/co2-data/master/owid-co2-data.csv
```

The 1.66 GB file used for the throughput measurement is the four taxi months
joined end to end (one header, 14,580,117 rows):

```bash
(cat yellow_tripdata_2026-06.csv; tail -n +2 yellow_tripdata_2026-07.csv; \
 tail -n +2 yellow_tripdata_2026-08.csv; tail -n +2 yellow_tripdata_2026-09.csv) > yellow_2026_06_to_09.csv
```

## Notes

1. **NYC data.** The TLC page says trip data "was not created by the TLC, and
   TLC makes no representations as to the accuracy of these data"; it is
   collected by the technology providers in the taxis. The collisions
   dataset's own description says the data "is preliminary and subject to
   change" as police reports are amended. Neither page I opened shows a
   named licence, and the collisions dataset's metadata has an empty licence
   field. NYC publishes both under its Open Data Law ("open by default").
   I treat them as public data, credit the publishers, and do not
   redistribute the full files.
2. **The Stack Overflow link.** The file name in the URL says 2024, but the
   README inside the zip says "The Public 2023 Stack Overflow Developer
   Survey Results" and the data matches the 2023 survey (89,184 responses).
   I describe it as the 2023 survey.
3. **The collisions export.** The bulk CSV download for this dataset returned
   "410 Gone" on the day, so the file comes from the API's CSV output. That
   output lower-cases the column names, writes dates as
   `2026-12-20T00:00:00.000`, and writes the `location` column as a quoted
   cell that contains line breaks. Because of those quoted line breaks the
   file has 6,462,449 physical lines for 2,314,710 records, which made it a
   good test of the CSV reader. The dataset was last updated on 23 Dec 2026
   according to its metadata.
4. **Our World in Data.** The repository README calls this file a legacy
   release that is still downloadable; the copy I got has years 1750 to 2025.
5. **Taxi samples in `examples/`.** `yellow_tripdata_2026-09_sample.csv` is
   every 1,938th row of the September file and `..._2026-08_sample.csv` is
   every 1,668th row of the August file (2,000 rows each), so each sample
   covers its whole month.
