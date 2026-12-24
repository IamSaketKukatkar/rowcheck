# Sketch accuracy against exact answers

Run on 24 Dec 2026 with `scripts/sketch_accuracy.py` on the four real files
described in [DATASETS.md](DATASETS.md).

The profiler keeps exact counts while a column is small and switches to
sketches when it grows past 10,000 distinct values. This script forces both
on: for every column it feeds the same values to the sketch and to an exact
Python `set` / sorted list, then compares.

## Summary

| Sketch | What was measured | Result | Theory |
|---|---|---|---|
| HyperLogLog, 16,384 registers (12 KB per column) | distinct count of the 51 columns that have more than 10,000 distinct values | largest error 1.41%, mean absolute error 0.51% | standard error 1.04 / sqrt(16,384) = 0.81% |
| DDSketch, 1% relative accuracy | 217 quantiles (p01, p05, p25, p50, p75, p95, p99 of 31 numeric columns) | largest relative error 0.997% | guaranteed at most 1% |

Things to know when reading the tables:

* The HyperLogLog error is a statistical spread, not a bound. About one
  column in three should land outside 0.81%, and the worst of 51 landing at
  1.41% (under two standard errors) is what the theory predicts.
* The DDSketch guarantee is *relative*. For latitude in New York (all values
  near 40.7) a 1% bucket is 0.4 degrees wide, so every quantile from p01 to
  p99 comes back as the same number, 40.8568. That is inside the guarantee
  and useless for telling one neighbourhood from another. A relative-error
  sketch is the wrong tool for values that sit in a narrow band far from
  zero. In exact mode (up to 10,000 distinct values) the profiler does not
  have this problem.
* Columns with fewer than 10,000 distinct values are not in the tables
  because the profiler reports them exactly.

## Raw output of the script


## data/yellow_tripdata_2026-09.csv (3,876,044 rows)

| column | exact distinct | HyperLogLog | error |
|---|---:|---:|---:|
| tpep_pickup_datetime | 1,769,264 | 1,792,822 | +1.33% |
| tpep_dropoff_datetime | 1,770,464 | 1,795,426 | +1.41% |
| fare_amount | 13,551 | 13,471 | -0.59% |
| total_amount | 20,928 | 20,940 | +0.06% |

| column | quantile | exact | DDSketch | relative error |
|---|---:|---:|---:|---:|
| fare_amount | p01 | 3.7 | 3.70615 | 0.166% |
| fare_amount | p05 | 5.8 | 5.75465 | 0.782% |
| fare_amount | p25 | 10.7 | 10.6977 | 0.021% |
| fare_amount | p50 | 17.7 | 17.6378 | 0.351% |
| fare_amount | p75 | 29.2 | 29.0803 | 0.410% |
| fare_amount | p95 | 64.96 | 64.7212 | 0.368% |
| fare_amount | p99 | 85.17 | 85.6354 | 0.546% |
| total_amount | p01 | 8.77 | 8.75848 | 0.131% |
| total_amount | p05 | 12.6 | 12.5539 | 0.366% |
| total_amount | p25 | 18.18 | 18.3577 | 0.977% |
| total_amount | p50 | 25.26 | 25.2811 | 0.084% |
| total_amount | p75 | 37.5 | 37.7155 | 0.575% |
| total_amount | p95 | 82.17 | 82.2774 | 0.131% |
| total_amount | p99 | 107.06 | 106.709 | 0.328% |

| distinct values fed | HyperLogLog | error |
|---:|---:|---:|
| 100 | 100 | +0.00% |
| 1,000 | 1,002 | +0.20% |
| 10,000 | 10,011 | +0.11% |
| 50,000 | 49,963 | -0.07% |
| 100,000 | 98,974 | -1.03% |
| 500,000 | 499,687 | -0.06% |
| 1,000,000 | 1,002,347 | +0.23% |
| 1,770,464 | 1,795,426 | +1.41% |

## data/collisions.csv (2,314,710 rows)

| column | exact distinct | HyperLogLog | error |
|---|---:|---:|---:|
| latitude | 131,555 | 132,674 | +0.85% |
| longitude | 102,038 | 101,947 | -0.09% |
| location | 361,799 | 361,973 | +0.05% |
| on_street_name | 17,927 | 18,042 | +0.64% |
| off_street_name | 255,461 | 252,446 | -1.18% |
| cross_street_name | 19,203 | 19,193 | -0.05% |
| collision_id | 2,314,710 | 2,335,449 | +0.90% |

| column | quantile | exact | DDSketch | relative error |
|---|---:|---:|---:|---:|
| latitude | p01 | 40.5445 | 40.8568 | 0.770% |
| latitude | p05 | 40.5955 | 40.8568 | 0.644% |
| latitude | p25 | 40.6672 | 40.8568 | 0.466% |
| latitude | p50 | 40.72 | 40.8568 | 0.336% |
| latitude | p75 | 40.7697 | 40.8568 | 0.214% |
| latitude | p95 | 40.8619 | 40.8568 | 0.012% |
| latitude | p99 | 40.8886 | 40.8568 | 0.078% |
| longitude | p01 | -74.1683 | -74.4475 | 0.376% |
| longitude | p05 | -74.0381 | -74.4475 | 0.553% |
| longitude | p25 | -73.9744 | -74.4475 | 0.639% |
| longitude | p50 | -73.9264 | -74.4475 | 0.705% |
| longitude | p75 | -73.8663 | -74.4475 | 0.787% |
| longitude | p95 | -73.7616 | -74.4475 | 0.930% |
| longitude | p99 | -73.7267 | -74.4475 | 0.978% |

| distinct values fed | HyperLogLog | error |
|---:|---:|---:|
| 100 | 100 | +0.00% |
| 1,000 | 995 | -0.50% |
| 10,000 | 10,011 | +0.11% |
| 50,000 | 49,933 | -0.13% |
| 100,000 | 99,947 | -0.05% |
| 500,000 | 492,069 | -1.59% |
| 1,000,000 | 980,000 | -2.00% |
| 2,000,000 | 2,012,158 | +0.61% |
| 2,314,710 | 2,335,449 | +0.90% |

## data/survey_results_public.csv (89,184 rows)

| column | exact distinct | HyperLogLog | error |
|---|---:|---:|---:|
| ResponseId | 89,184 | 88,721 | -0.52% |
| LanguageHaveWorkedWith | 32,641 | 32,855 | +0.66% |
| LanguageWantToWorkWith | 29,602 | 29,670 | +0.23% |
| DatabaseHaveWorkedWith | 11,096 | 11,123 | +0.24% |
| DatabaseWantToWorkWith | 10,485 | 10,531 | +0.44% |
| WebframeHaveWorkedWith | 15,144 | 15,177 | +0.22% |
| WebframeWantToWorkWith | 14,620 | 14,578 | -0.29% |
| MiscTechHaveWorkedWith | 10,322 | 10,388 | +0.64% |
| MiscTechWantToWorkWith | 11,775 | 11,837 | +0.53% |
| ToolsTechHaveWorkedWith | 33,133 | 32,832 | -0.91% |
| ToolsTechWantToWorkWith | 27,456 | 27,216 | -0.87% |
| NEWCollabToolsHaveWorkedWith | 21,262 | 21,164 | -0.46% |
| NEWCollabToolsWantToWorkWith | 13,659 | 13,614 | -0.33% |
| SOAI | 43,059 | 42,533 | -1.22% |

| column | quantile | exact | DDSketch | relative error |
|---|---:|---:|---:|---:|
| ResponseId | p01 | 892 | 889 | 0.336% |
| ResponseId | p05 | 4460 | 4493 | 0.740% |
| ResponseId | p25 | 22296 | 22254 | 0.188% |
| ResponseId | p50 | 44592 | 44815 | 0.500% |
| ResponseId | p75 | 66888 | 66858 | 0.045% |
| ResponseId | p95 | 84724 | 84993 | 0.318% |
| ResponseId | p99 | 88292 | 88462 | 0.193% |

| distinct values fed | HyperLogLog | error |
|---:|---:|---:|
| 100 | 100 | +0.00% |
| 1,000 | 1,014 | +1.40% |
| 10,000 | 9,970 | -0.30% |
| 50,000 | 50,045 | +0.09% |
| 89,184 | 88,721 | -0.52% |

## data/owid-co2-data.csv (56,269 rows)

| column | exact distinct | HyperLogLog | error |
|---|---:|---:|---:|
| population | 42,880 | 43,115 | +0.55% |
| gdp | 15,364 | 15,281 | -0.54% |
| co2 | 16,732 | 16,714 | -0.11% |
| co2_growth_prct | 16,784 | 16,885 | +0.60% |
| co2_including_luc | 20,313 | 20,423 | +0.54% |
| co2_including_luc_growth_abs | 12,772 | 12,709 | -0.49% |
| co2_including_luc_growth_prct | 17,084 | 17,216 | +0.77% |
| co2_including_luc_per_capita | 12,330 | 12,469 | +1.13% |
| co2_including_luc_per_unit_energy | 10,051 | 10,046 | -0.05% |
| co2_per_unit_energy | 10,543 | 10,512 | -0.29% |
| coal_co2 | 10,992 | 10,953 | -0.35% |
| cumulative_cement_co2 | 11,264 | 11,285 | +0.19% |
| cumulative_co2 | 22,180 | 22,276 | +0.43% |
| cumulative_co2_including_luc | 23,663 | 23,787 | +0.52% |
| cumulative_coal_co2 | 16,612 | 16,606 | -0.04% |
| cumulative_luc_co2 | 32,820 | 32,751 | -0.21% |
| cumulative_oil_co2 | 18,403 | 18,328 | -0.41% |
| energy_per_capita | 10,625 | 10,644 | +0.18% |
| ghg_per_capita | 16,041 | 16,018 | -0.14% |
| land_use_change_co2 | 21,274 | 21,194 | -0.38% |
| land_use_change_co2_per_capita | 11,911 | 11,950 | +0.33% |
| methane | 19,109 | 19,251 | +0.74% |
| nitrous_oxide | 12,886 | 12,988 | +0.79% |
| oil_co2 | 11,289 | 11,283 | -0.05% |
| total_ghg | 26,445 | 26,635 | +0.72% |
| total_ghg_excluding_lucf | 18,564 | 18,663 | +0.53% |

| column | quantile | exact | DDSketch | relative error |
|---|---:|---:|---:|---:|
| population | p01 | 2759 | 2780 | 0.761% |
| population | p05 | 16853 | 16819 | 0.202% |
| population | p25 | 339164 | 337856 | 0.386% |
| population | p50 | 2.28578e+06 | 2.30465e+06 | 0.825% |
| population | p75 | 9.70863e+06 | 9.72768e+06 | 0.196% |
| population | p95 | 2.30802e+08 | 2.29311e+08 | 0.646% |
| population | p99 | 1.26958e+09 | 1.28067e+09 | 0.873% |
| gdp | p01 | 2.1715e+08 | 2.15957e+08 | 0.549% |
| gdp | p05 | 1.11701e+09 | 1.11336e+09 | 0.327% |
| gdp | p25 | 7.70744e+09 | 7.74807e+09 | 0.527% |
| gdp | p50 | 2.70143e+10 | 2.67754e+10 | 0.884% |
| gdp | p75 | 1.20383e+11 | 1.20005e+11 | 0.314% |
| gdp | p95 | 1.07961e+12 | 1.08313e+12 | 0.326% |
| gdp | p99 | 3.86087e+12 | 3.89579e+12 | 0.904% |
| co2 | p01 | 0 | 0 | 0.000% |
| co2 | p05 | 0 | 0 | 0.000% |
| co2 | p25 | 0.341 | 0.342979 | 0.580% |
| co2 | p50 | 4.668 | 4.71148 | 0.931% |
| co2 | p75 | 51.61 | 51.9396 | 0.639% |
| co2 | p95 | 1865.45 | 1863.48 | 0.106% |
| co2 | p99 | 9422.81 | 9416.84 | 0.063% |
| co2_growth_prct | p01 | -52.381 | -51.9396 | 0.843% |
| co2_growth_prct | p05 | -17.949 | -17.9941 | 0.252% |
| co2_growth_prct | p25 | -1.048 | -1.05122 | 0.307% |
| co2_growth_prct | p50 | 3.789 | 3.78102 | 0.211% |
| co2_growth_prct | p75 | 10.811 | 10.9138 | 0.951% |
| co2_growth_prct | p95 | 40.694 | 40.8568 | 0.400% |
| co2_growth_prct | p99 | 177.707 | 175.936 | 0.996% |
| co2_including_luc | p01 | -0.073 | -0.0735245 | 0.718% |
| co2_including_luc | p05 | 0.148 | 0.148064 | 0.043% |
| co2_including_luc | p25 | 6.176 | 6.23396 | 0.938% |
| co2_including_luc | p50 | 26.106 | 26.3129 | 0.793% |
| co2_including_luc | p75 | 113.233 | 113.308 | 0.066% |
| co2_including_luc | p95 | 2653.1 | 2671.01 | 0.675% |
| co2_including_luc | p99 | 9502.33 | 9416.84 | 0.900% |
| co2_including_luc_growth_abs | p01 | -162.377 | -162.409 | 0.020% |
| co2_including_luc_growth_abs | p05 | -20.475 | -20.2884 | 0.911% |
| co2_including_luc_growth_abs | p25 | -0.614 | -0.612586 | 0.230% |
| co2_including_luc_growth_abs | p50 | 0.103 | 0.103299 | 0.290% |
| co2_including_luc_growth_abs | p75 | 2.483 | 2.48427 | 0.051% |
| co2_including_luc_growth_abs | p95 | 58.696 | 58.562 | 0.228% |
| co2_including_luc_growth_abs | p99 | 299.139 | 301.913 | 0.927% |
| co2_including_luc_growth_prct | p01 | -62.996 | -63.4396 | 0.704% |
| co2_including_luc_growth_prct | p05 | -22.484 | -22.4222 | 0.275% |
| co2_including_luc_growth_prct | p25 | -3.403 | -3.4212 | 0.535% |
| co2_including_luc_growth_prct | p50 | 1.299 | 1.30991 | 0.840% |
| co2_including_luc_growth_prct | p75 | 6.294 | 6.23396 | 0.954% |
| co2_including_luc_growth_prct | p95 | 30.602 | 30.8786 | 0.904% |
| co2_including_luc_growth_prct | p99 | 120.057 | 120.315 | 0.215% |
| co2_including_luc_per_capita | p01 | -0.146 | -0.145132 | 0.595% |
| co2_including_luc_per_capita | p05 | 0.356 | 0.356977 | 0.274% |
| co2_including_luc_per_capita | p25 | 1.757 | 1.76821 | 0.638% |
| co2_including_luc_per_capita | p50 | 4.233 | 4.26311 | 0.711% |
| co2_including_luc_per_capita | p75 | 8.518 | 8.58504 | 0.787% |
| co2_including_luc_per_capita | p95 | 22.32 | 22.4222 | 0.458% |
| co2_including_luc_per_capita | p99 | 35.875 | 35.519 | 0.992% |
| co2_including_luc_per_unit_energy | p01 | -15.499 | -15.6433 | 0.931% |
| co2_including_luc_per_unit_energy | p05 | 106.668 | 106.709 | 0.038% |
| co2_including_luc_per_unit_energy | p25 | 205.33 | 206.464 | 0.552% |
| co2_including_luc_per_unit_energy | p50 | 278.097 | 278.7 | 0.217% |
| co2_including_luc_per_unit_energy | p75 | 707.432 | 713.49 | 0.856% |
| co2_including_luc_per_unit_energy | p95 | 4443.51 | 4403.83 | 0.893% |
| co2_including_luc_per_unit_energy | p99 | 13190.4 | 13230.3 | 0.303% |
| co2_per_unit_energy | p01 | 57.901 | 57.4023 | 0.861% |
| co2_per_unit_energy | p05 | 117.55 | 117.932 | 0.325% |
| co2_per_unit_energy | p25 | 186.236 | 186.816 | 0.311% |
| co2_per_unit_energy | p50 | 220.596 | 219.232 | 0.618% |
| co2_per_unit_energy | p75 | 258.723 | 257.272 | 0.561% |
| co2_per_unit_energy | p95 | 378.435 | 376.21 | 0.588% |
| co2_per_unit_energy | p99 | 768.776 | 772.917 | 0.539% |
| coal_co2 | p01 | 0 | 0 | 0.000% |
| coal_co2 | p05 | 0 | 0 | 0.000% |
| coal_co2 | p25 | 0.068 | 0.0678715 | 0.189% |
| coal_co2 | p50 | 2.063 | 2.07503 | 0.583% |
| coal_co2 | p75 | 27.661 | 27.3868 | 0.991% |
| coal_co2 | p95 | 992.47 | 982.578 | 0.997% |
| coal_co2 | p99 | 3673.89 | 3678.37 | 0.122% |
| cumulative_cement_co2 | p01 | 0 | 0 | 0.000% |
| cumulative_cement_co2 | p05 | 0 | 0 | 0.000% |
| cumulative_cement_co2 | p25 | 0 | 0 | 0.000% |
| cumulative_cement_co2 | p50 | 0 | 0 | 0.000% |
| cumulative_cement_co2 | p75 | 3.806 | 3.78102 | 0.656% |
| cumulative_cement_co2 | p95 | 301.669 | 301.913 | 0.081% |
| cumulative_cement_co2 | p99 | 3572.29 | 3605.53 | 0.930% |
| cumulative_co2 | p01 | 0 | 0 | 0.000% |
| cumulative_co2 | p05 | 0.009 | 0.00900291 | 0.032% |
| cumulative_co2 | p25 | 3.8 | 3.78102 | 0.499% |
| cumulative_co2 | p50 | 73.749 | 74.4475 | 0.947% |
| cumulative_co2 | p75 | 1099.84 | 1107.86 | 0.729% |
| cumulative_co2 | p95 | 40467.7 | 40550.5 | 0.205% |
| cumulative_co2 | p99 | 301496 | 299650 | 0.612% |
| cumulative_co2_including_luc | p01 | 0.029 | 0.0287198 | 0.966% |
| cumulative_co2_including_luc | p05 | 2.861 | 2.85761 | 0.119% |
| cumulative_co2_including_luc | p25 | 157.338 | 156.041 | 0.824% |
| cumulative_co2_including_luc | p50 | 909.111 | 907.031 | 0.229% |
| cumulative_co2_including_luc | p75 | 4685.71 | 4676.16 | 0.204% |
| cumulative_co2_including_luc | p95 | 119667 | 119413 | 0.213% |
| cumulative_co2_including_luc | p99 | 529117 | 524599 | 0.854% |
| cumulative_coal_co2 | p01 | 0 | 0 | 0.000% |
| cumulative_coal_co2 | p05 | 0.001 | 0.000997478 | 0.252% |
| cumulative_coal_co2 | p25 | 1.558 | 1.56826 | 0.658% |
| cumulative_coal_co2 | p50 | 56.985 | 57.4023 | 0.732% |
| cumulative_coal_co2 | p75 | 918.638 | 925.355 | 0.731% |
| cumulative_coal_co2 | p95 | 47135.2 | 47586.7 | 0.958% |
| cumulative_coal_co2 | p99 | 207819 | 209056 | 0.595% |
| cumulative_luc_co2 | p01 | -53.037 | -52.9889 | 0.091% |
| cumulative_luc_co2 | p05 | -0.495 | -0.491608 | 0.685% |
| cumulative_luc_co2 | p25 | 7.554 | 7.61422 | 0.797% |
| cumulative_luc_co2 | p50 | 228.606 | 228.179 | 0.187% |
| cumulative_luc_co2 | p75 | 1420.09 | 1408.37 | 0.825% |
| cumulative_luc_co2 | p95 | 39705.5 | 39747.5 | 0.106% |
| cumulative_luc_co2 | p99 | 172041 | 171160 | 0.513% |
| cumulative_oil_co2 | p01 | 0 | 0 | 0.000% |
| cumulative_oil_co2 | p05 | 0 | 0 | 0.000% |
| cumulative_oil_co2 | p25 | 0.93 | 0.932345 | 0.252% |
| cumulative_oil_co2 | p50 | 23.845 | 23.8088 | 0.152% |
| cumulative_oil_co2 | p75 | 305.788 | 308.013 | 0.728% |
| cumulative_oil_co2 | p95 | 10324.2 | 10407.3 | 0.805% |
| cumulative_oil_co2 | p99 | 96982.8 | 97766.1 | 0.808% |
| energy_per_capita | p01 | 0 | 0 | 0.000% |
| energy_per_capita | p05 | 356.651 | 354.301 | 0.659% |
| energy_per_capita | p25 | 2700.67 | 2724.97 | 0.900% |
| energy_per_capita | p50 | 11813.6 | 11734.2 | 0.672% |
| energy_per_capita | p75 | 34632.6 | 34554.7 | 0.225% |
| energy_per_capita | p95 | 84092.6 | 83310.3 | 0.930% |
| energy_per_capita | p99 | 158422 | 158000 | 0.266% |
| ghg_per_capita | p01 | -0.299 | -0.29817 | 0.277% |
| ghg_per_capita | p05 | 0.307 | 0.304194 | 0.914% |
| ghg_per_capita | p25 | 1.943 | 1.95418 | 0.576% |
| ghg_per_capita | p50 | 4.282 | 4.26311 | 0.441% |
| ghg_per_capita | p75 | 9.235 | 9.30009 | 0.705% |
| ghg_per_capita | p95 | 27.181 | 27.3868 | 0.757% |
| ghg_per_capita | p99 | 48.371 | 47.9462 | 0.878% |
| land_use_change_co2 | p01 | -14.853 | -14.7323 | 0.813% |
| land_use_change_co2 | p05 | -1.475 | -1.47693 | 0.131% |
| land_use_change_co2 | p25 | 0.016 | 0.0160799 | 0.499% |
| land_use_change_co2 | p50 | 2.921 | 2.91534 | 0.194% |
| land_use_change_co2 | p75 | 19.758 | 19.8867 | 0.651% |
| land_use_change_co2 | p95 | 615.752 | 620.276 | 0.735% |
| land_use_change_co2 | p99 | 2218.59 | 2231 | 0.559% |
| land_use_change_co2_per_capita | p01 | -2.47 | -2.48427 | 0.578% |
| land_use_change_co2_per_capita | p05 | -0.438 | -0.436015 | 0.453% |
| land_use_change_co2_per_capita | p25 | 0.084 | 0.0845737 | 0.683% |
| land_use_change_co2_per_capita | p50 | 1.001 | 1.01 | 0.899% |
| land_use_change_co2_per_capita | p75 | 3.52 | 3.49031 | 0.843% |
| land_use_change_co2_per_capita | p95 | 16.074 | 15.9593 | 0.714% |
| land_use_change_co2_per_capita | p99 | 32.239 | 32.1389 | 0.311% |
| methane | p01 | 0.001 | 0.000997478 | 0.252% |
| methane | p05 | 0.008 | 0.00798484 | 0.190% |
| methane | p25 | 0.389 | 0.386709 | 0.589% |
| methane | p50 | 3.462 | 3.49031 | 0.818% |
| methane | p75 | 18.546 | 18.7285 | 0.984% |
| methane | p95 | 492.03 | 487.922 | 0.835% |
| methane | p99 | 1961.92 | 1978.72 | 0.856% |
| nitrous_oxide | p01 | 0 | 0 | 0.000% |
| nitrous_oxide | p05 | 0.001 | 0.000997478 | 0.252% |
| nitrous_oxide | p25 | 0.071 | 0.0706414 | 0.505% |
| nitrous_oxide | p50 | 0.706 | 0.704645 | 0.192% |
| nitrous_oxide | p75 | 5.15 | 5.1039 | 0.895% |
| nitrous_oxide | p95 | 100.282 | 100.495 | 0.212% |
| nitrous_oxide | p99 | 489.679 | 487.922 | 0.359% |
| oil_co2 | p01 | 0 | 0 | 0.000% |
| oil_co2 | p05 | 0 | 0 | 0.000% |
| oil_co2 | p25 | 0.092 | 0.0916178 | 0.415% |
| oil_co2 | p50 | 1.381 | 1.39091 | 0.718% |
| oil_co2 | p75 | 14.187 | 14.1546 | 0.229% |
| oil_co2 | p95 | 376.227 | 376.21 | 0.005% |
| oil_co2 | p99 | 2568.65 | 2566.28 | 0.092% |
| total_ghg | p01 | -0.126 | -0.126171 | 0.136% |
| total_ghg | p05 | 0.009 | 0.00900291 | 0.032% |
| total_ghg | p25 | 1.502 | 1.50676 | 0.317% |
| total_ghg | p50 | 14.604 | 14.7323 | 0.878% |
| total_ghg | p75 | 76.501 | 75.9515 | 0.718% |
| total_ghg | p95 | 2243.13 | 2231 | 0.541% |
| total_ghg | p99 | 10067.8 | 9999.17 | 0.682% |
| total_ghg_excluding_lucf | p01 | 0 | 0 | 0.000% |
| total_ghg_excluding_lucf | p05 | 0.006 | 0.00603475 | 0.579% |
| total_ghg_excluding_lucf | p25 | 0.221 | 0.220888 | 0.051% |
| total_ghg_excluding_lucf | p50 | 2.222 | 2.20334 | 0.840% |
| total_ghg_excluding_lucf | p75 | 27.851 | 27.94 | 0.320% |
| total_ghg_excluding_lucf | p95 | 966.838 | 963.121 | 0.384% |
| total_ghg_excluding_lucf | p99 | 7162.09 | 7117.03 | 0.629% |

| distinct values fed | HyperLogLog | error |
|---:|---:|---:|
| 100 | 100 | +0.00% |
| 1,000 | 1,004 | +0.40% |
| 10,000 | 10,102 | +1.02% |
| 42,880 | 43,115 | +0.55% |

{
  "hyperloglog_columns": 51,
  "hyperloglog_max_abs_error": 0.014099128815948813,
  "hyperloglog_mean_abs_error": 0.005057324884482918,
  "ddsketch_quantiles": 217,
  "ddsketch_max_error": 0.009967103340721165
}
