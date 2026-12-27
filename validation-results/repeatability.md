# Repeatability analysis

Across-repeat statistics use sample stdev (`n-1`) and coefficient of variation `CV = stdev / mean * 100`. Each configuration group was repeated at least 5 times with identical protocol and infrastructure settings.

## Summary

- Repeated groups: 35
- RPS 2xx CV%: mean 27.42, median 19.18, max 76.01
- RPS total CV%: mean 23.92, median 18.15, max 83.50
- p95 2xx latency CV%: mean 22.71, median 14.44, max 130.00
- Groups with RPS 2xx CV ≤5%: 6/35; ≤10%: 8/35; >15%: 22/35

## Per-group repeatability

| candidate | mode | identity | VUs | workers | n | RPS 2xx mean±sd (CV%) | RPS 429 mean±sd (CV%) | p95 2xx mean±sd (CV%) | p95 429 mean±sd (CV%) | CPU% mean±sd (CV%) |
|---|---|---|---|---|---|---|---|---|---|---|
| redis_sdk | minimal | default | 50 | 1 | 2 | 29.3 ± 16.7 (57.0%) | 0.0 ± 0.0 (0.0%) | 4163.2 ± 2035.3 (48.9%) | 0.0 ± 0.0 (0.0%) | 12.3 ± 0.7 (5.8%) |
| slowapi | minimal | default | 50 | 1 | 2 | 11.2 ± 6.0 (54.0%) | 0.0 ± 0.0 (0.0%) | 6435.9 ± 575.8 (8.9%) | 0.0 ± 0.0 (0.0%) | 6.7 ± 1.1 (15.9%) |
| limits_direct | minimal | default | 50 | 1 | 4 | 14.5 ± 6.4 (44.5%) | 0.0 ± 0.0 (0.0%) | 9939.1 ± 4624.1 (46.5%) | 0.0 ± 0.0 (0.0%) | 12.5 ± 0.2 (1.7%) |
| redis_sdk | ip | default | 50 | 1 | 3 | 33.0 ± 25.0 (76.0%) | 0.0 ± 0.0 (0.0%) | 10434.6 ± 13564.5 (130.0%) | 0.0 ± 0.0 (0.0%) | 15.2 ± 4.7 (31.1%) |
| slowapi | ip | default | 50 | 1 | 2 | 2.7 ± 0.3 (12.3%) | 0.0 ± 0.0 (0.0%) | 7055.8 ± 177.6 (2.5%) | 0.0 ± 0.0 (0.0%) | 7.6 ± 0.4 (5.6%) |
| limits_direct | ip | default | 50 | 1 | 3 | 12.8 ± 6.9 (53.9%) | 0.0 ± 0.0 (0.0%) | 11965.6 ± 2156.5 (18.0%) | 0.0 ± 0.0 (0.0%) | 13.3 ± 1.1 (8.5%) |
| redis_sdk | user | default | 50 | 1 | 2 | 9.7 ± 5.7 (59.2%) | 0.0 ± 0.0 (0.0%) | 15939.1 ± 11838.1 (74.3%) | 0.0 ± 0.0 (0.0%) | 12.8 ± 0.1 (0.6%) |
| limits_direct | dual | default | 50 | 1 | 2 | 94.1 ± 2.7 (2.8%) | 0.0 ± 0.0 (0.0%) | 1325.5 ± 20.5 (1.5%) | 0.0 ± 0.0 (0.0%) | 25.4 ± 0.4 (1.4%) |
| redis_sdk | ip_tenant | default | 50 | 1 | 3 | 4.6 ± 0.7 (15.4%) | 614.7 ± 42.2 (6.9%) | 2073.8 ± 300.9 (14.5%) | 309.9 ± 48.0 (15.5%) | 26.5 ± 1.1 (4.2%) |
| slowapi | ip_tenant | default | 50 | 1 | 3 | 4.9 ± 0.5 (9.1%) | 14.4 ± 7.2 (50.3%) | 10400.8 ± 1171.2 (11.3%) | 4369.5 ± 205.8 (4.7%) | 4.3 ± 1.0 (21.9%) |
| limits_direct | ip_tenant | default | 50 | 1 | 2 | 4.2 ± 0.0 (0.1%) | 577.2 ± 3.2 (0.6%) | 2226.0 ± 69.9 (3.1%) | 330.7 ± 37.7 (11.4%) | 27.6 ± 0.1 (0.3%) |
| redis_sdk | user_tenant | default | 50 | 1 | 3 | 5.3 ± 0.7 (13.3%) | 676.9 ± 102.6 (15.2%) | 1563.3 ± 225.7 (14.4%) | 280.9 ± 46.1 (16.4%) | 34.5 ± 3.4 (9.9%) |
| slowapi | user_tenant | default | 50 | 1 | 2 | 5.1 ± 0.7 (14.2%) | 13.9 ± 5.0 (35.9%) | 9080.5 ± 239.2 (2.6%) | 4769.1 ± 517.1 (10.8%) | 4.1 ± 0.3 (6.9%) |
| redis_sdk | otp | otp | 50 | 1 | 2 | 16.7 ± 0.0 (0.0%) | 313.7 ± 10.5 (3.3%) | 697.7 ± 48.4 (6.9%) | 639.7 ± 4.9 (0.8%) | 28.5 ± 0.7 (2.5%) |
| slowapi | otp | otp | 50 | 1 | 5 | 9.9 ± 3.9 (39.0%) | 0.3 ± 0.5 (211.2%) | 7781.8 ± 1646.5 (21.2%) | 3061.9 ± 4203.9 (137.3%) | 1.4 ± 0.5 (35.1%) |
| limits_direct | otp | otp | 50 | 1 | 3 | 16.7 ± 0.0 (0.0%) | 361.2 ± 35.2 (9.7%) | 696.4 ± 85.2 (12.2%) | 625.2 ± 7.8 (1.2%) | 25.0 ± 1.8 (7.2%) |
| redis_sdk | dual | nat | 50 | 1 | 2 | 88.4 ± 3.6 (4.1%) | 41.5 ± 27.2 (65.5%) | 1392.2 ± 2.0 (0.1%) | 211.8 ± 7.1 (3.3%) | 27.4 ± 0.4 (1.3%) |
| redis_sdk | dual | rotating_ip | 50 | 1 | 2 | 63.4 ± 9.8 (15.5%) | 98.4 ± 41.7 (42.4%) | 1396.2 ± 101.7 (7.3%) | 431.2 ± 122.7 (28.5%) | 30.1 ± 3.8 (12.7%) |
| slowapi | dual | anonymous | 50 | 1 | 2 | 19.8 ± 3.8 (19.2%) | 0.0 ± 0.0 (0.0%) | 4077.5 ± 511.8 (12.6%) | 0.0 ± 0.0 (0.0%) | 7.2 ± 2.1 (29.5%) |
| slowapi | dual | nat | 50 | 1 | 2 | 13.3 ± 1.9 (14.4%) | 0.0 ± 0.0 (0.0%) | 8179.5 ± 493.9 (6.0%) | 0.0 ± 0.0 (0.0%) | 4.0 ± 0.4 (8.7%) |
| slowapi | dual | rotating_ip | 50 | 1 | 2 | 15.8 ± 7.6 (48.4%) | 0.0 ± 0.0 (0.0%) | 6774.4 ± 3542.3 (52.3%) | 0.0 ± 0.0 (0.0%) | 4.7 ± 1.3 (27.1%) |
| limits_direct | dual | anonymous | 50 | 1 | 2 | 109.5 ± 17.1 (15.7%) | 0.0 ± 0.0 (0.0%) | 828.9 ± 77.9 (9.4%) | 0.0 ± 0.0 (0.0%) | 37.1 ± 2.8 (7.4%) |
| limits_direct | dual | nat | 50 | 1 | 2 | 98.8 ± 15.9 (16.1%) | 0.2 ± 0.2 (141.4%) | 1311.2 ± 191.8 (14.6%) | 104.6 ± 147.9 (141.4%) | 27.8 ± 3.6 (13.0%) |
| limits_direct | dual | rotating_ip | 50 | 1 | 4 | 69.6 ± 16.3 (23.4%) | 126.1 ± 40.1 (31.8%) | 1367.4 ± 100.0 (7.3%) | 286.2 ± 43.9 (15.3%) | 30.9 ± 3.6 (11.7%) |
| redis_sdk | ip | default | 10 | 1 | 2 | 76.0 ± 46.1 (60.7%) | 0.0 ± 0.0 (0.0%) | 639.3 ± 319.9 (50.0%) | 0.0 ± 0.0 (0.0%) | 20.3 ± 10.9 (53.6%) |
| redis_sdk | ip | default | 20 | 1 | 4 | 144.2 ± 46.3 (32.1%) | 0.0 ± 0.0 (0.0%) | 542.7 ± 124.0 (22.8%) | 0.0 ± 0.0 (0.0%) | 36.5 ± 8.8 (24.1%) |
| redis_sdk | ip | default | 100 | 1 | 2 | 204.4 ± 0.4 (0.2%) | 0.0 ± 0.0 (0.0%) | 1068.4 ± 24.2 (2.3%) | 0.0 ± 0.0 (0.0%) | 49.4 ± 0.5 (1.0%) |
| slowapi | ip | default | 10 | 1 | 3 | 30.7 ± 18.7 (60.9%) | 0.0 ± 0.0 (0.0%) | 1361.7 ± 575.2 (42.2%) | 0.0 ± 0.0 (0.0%) | 7.9 ± 4.2 (53.4%) |
| slowapi | ip | default | 20 | 1 | 2 | 46.2 ± 14.1 (30.6%) | 0.0 ± 0.0 (0.0%) | 1287.3 ± 326.4 (25.4%) | 0.0 ± 0.0 (0.0%) | 12.0 ± 1.7 (14.1%) |
| slowapi | ip | default | 250 | 1 | 2 | 30.0 ± 11.8 (39.5%) | 0.0 ± 0.0 (0.0%) | 15685.2 ± 3158.1 (20.1%) | 0.0 ± 0.0 (0.0%) | 9.4 ± 4.5 (48.1%) |
| limits_direct | ip | default | 10 | 1 | 3 | 74.2 ± 33.8 (45.6%) | 0.0 ± 0.0 (0.0%) | 621.8 ± 226.8 (36.5%) | 0.0 ± 0.0 (0.0%) | 19.4 ± 7.8 (40.0%) |
| limits_direct | ip | default | 250 | 1 | 3 | 102.2 ± 13.1 (12.8%) | 0.0 ± 0.0 (0.0%) | 4960.6 ± 327.6 (6.6%) | 0.0 ± 0.0 (0.0%) | 28.3 ± 3.8 (13.3%) |
| baseline | off | default | 50 | 2 | 2 | 249.8 ± 16.6 (6.6%) | 0.0 ± 0.0 (0.0%) | 644.6 ± 49.0 (7.6%) | 0.0 ± 0.0 (0.0%) | 58.5 ± 4.0 (6.9%) |
| baseline | off | default | 50 | 4 | 3 | 514.6 ± 196.4 (38.2%) | 0.0 ± 0.0 (0.0%) | 388.5 ± 106.5 (27.4%) | 0.0 ± 0.0 (0.0%) | 118.4 ± 31.5 (26.6%) |
| redis_sdk | ip | default | 50 | 2 | 2 | 218.8 ± 54.5 (24.9%) | 342.9 ± 459.7 (134.1%) | 582.7 ± 159.6 (27.4%) | 204.8 ± 2.0 (1.0%) | 71.1 ± 8.1 (11.3%) |

## Largest RPS 2xx variability (top 10)

| candidate | mode | identity | VUs | workers | n | RPS 2xx mean | stdev | CV% |
|---|---|---|---|---|---|---|---|---|
| redis_sdk | ip | default | 50 | 1 | 3 | 33.0 | 25.0 | 76.0 |
| slowapi | ip | default | 10 | 1 | 3 | 30.7 | 18.7 | 60.9 |
| redis_sdk | ip | default | 10 | 1 | 2 | 76.0 | 46.1 | 60.7 |
| redis_sdk | user | default | 50 | 1 | 2 | 9.7 | 5.7 | 59.2 |
| redis_sdk | minimal | default | 50 | 1 | 2 | 29.3 | 16.7 | 57.0 |
| slowapi | minimal | default | 50 | 1 | 2 | 11.2 | 6.0 | 54.0 |
| limits_direct | ip | default | 50 | 1 | 3 | 12.8 | 6.9 | 53.9 |
| slowapi | dual | rotating_ip | 50 | 1 | 2 | 15.8 | 7.6 | 48.4 |
| limits_direct | ip | default | 10 | 1 | 3 | 74.2 | 33.8 | 45.6 |
| limits_direct | minimal | default | 50 | 1 | 4 | 14.5 | 6.4 | 44.5 |

## Interpretation notes

- Fixed-window quotas reset 60 s after the first hit in each window; a 30 s warm-up + 120 s measurement crosses two or three window boundaries depending on when the key was created, so accepted counts for quota-bound modes include boundary effects and can vary slightly between repeats. Rejected RPS and total RPS are less affected.
- The host also ran Postgres and Redis in Docker Desktop on the same machine; CPU sharing limits absolute throughput and adds run-to-run noise, as shown by the baseline CV. Comparisons should use medians/means and spreads together.
- Latency percentiles are recorded per run by k6 and then averaged across repeats; they are not pooled percentiles.
