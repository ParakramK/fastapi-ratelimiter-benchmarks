# Validation phase summary

Generated from 101 runs / 47 groups at 30 s warm-up + 120 s measurement + 10 s cooldown, 5 repeats per group, 4 isolated lanes (shared host CPU; see `validation-results/README.md` for isolation, pool configuration, identity/auth, proxy and OTP definitions, and `validation-results/report.md` for the production-candidate answers).

All RPS columns are measured separately: `RPS 2xx` is accepted/successful throughput, `RPS 429` is rejected throughput, `RPS total` is the sum and is not labeled application throughput. Values are mean ± sample stdev across repeats. Full per-group mean/median/stdev, latency percentiles, Redis command breakdown, resource utilization and repeatability are in `validation-results/tables.md`, `repeatability.md`, `failures.md` and `correctness.md`.

## Core comparison (VUs=50, workers=1)

| candidate | mode | identity | vus | workers | n | RPS 2xx (mean±sd) | RPS 429 (mean±sd) | RPS err | RPS total | 2xx share | p95 2xx ms | p95 429 ms | p95 err ms | Redis ops/req | Redis us/call | app CPU% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| redis_sdk | minimal | default | 50 | 1 | 2 | 29.3 ± 16.7 | 0.0 ± 0.0 | 7.5 | 36.9 | 100.0% | 4163.2 | 0.0 | 2457.9 | 3.96 | 57.84 | 12 |
| slowapi | minimal | default | 50 | 1 | 2 | 11.2 ± 6.0 | 0.0 ± 0.0 | 5.2 | 16.4 | 100.0% | 6435.9 | 0.0 | 4501.4 | 2.00 | 91.46 | 7 |
| limits_direct | minimal | default | 50 | 1 | 4 | 14.5 ± 6.4 | 0.0 ± 0.0 | 15.7 | 30.2 | 100.0% | 9939.1 | 0.0 | 3817.5 | 1.95 | 68.01 | 12 |
| redis_sdk | ip | default | 50 | 1 | 3 | 33.0 ± 25.0 | 0.0 ± 0.0 | 12.1 | 45.0 | 100.0% | 10434.6 | 0.0 | 3891.1 | 3.96 | 42.01 | 15 |
| slowapi | ip | default | 50 | 1 | 2 | 2.7 ± 0.3 | 0.0 ± 0.0 | 11.4 | 14.1 | 100.0% | 7055.8 | 0.0 | 6892.0 | 1.94 | 104.31 | 8 |
| limits_direct | ip | default | 50 | 1 | 3 | 12.8 ± 6.9 | 0.0 ± 0.0 | 18.6 | 31.4 | 100.0% | 11965.6 | 0.0 | 3677.3 | 1.94 | 60.75 | 13 |
| redis_sdk | user | default | 50 | 1 | 2 | 9.7 ± 5.7 | 0.0 ± 0.0 | 18.2 | 27.9 | 100.0% | 15939.1 | 0.0 | 3898.4 | 3.85 | 55.66 | 13 |
| redis_sdk | dual | default | 50 | 1 | 1 | 88.9 ± 0.0 | 0.0 ± 0.0 | 0.0 | 88.9 | 100.0% | 1444.2 | 0.0 | 0.0 | 8.03 | 13.80 | 26 |
| slowapi | dual | default | 50 | 1 | 1 | 13.6 ± 0.0 | 0.0 ± 0.0 | 0.0 | 13.6 | 100.0% | 7031.8 | 0.0 | 2044.7 | 4.12 | 26.83 | 4 |
| limits_direct | dual | default | 50 | 1 | 2 | 94.1 ± 2.7 | 0.0 ± 0.0 | 0.0 | 94.1 | 100.0% | 1325.5 | 0.0 | 0.0 | 4.03 | 17.12 | 25 |
| redis_sdk | ip_tenant | default | 50 | 1 | 3 | 4.6 ± 0.7 | 614.7 ± 42.2 | 2.5 | 621.8 | 0.7% | 2073.8 | 309.9 | 2500.8 | 4.81 | 7.27 | 26 |
| slowapi | ip_tenant | default | 50 | 1 | 3 | 4.9 ± 0.5 | 14.4 ± 7.2 | 1.8 | 21.1 | 25.6% | 10400.8 | 4369.5 | 6804.9 | 4.02 | 25.11 | 4 |
| limits_direct | ip_tenant | default | 50 | 1 | 2 | 4.2 ± 0.0 | 577.2 ± 3.2 | 2.8 | 584.2 | 0.7% | 2226.0 | 330.7 | 1505.5 | 2.92 | 8.96 | 28 |
| redis_sdk | user_tenant | default | 50 | 1 | 3 | 5.3 ± 0.7 | 676.9 ± 102.6 | 1.6 | 683.8 | 0.8% | 1563.3 | 280.9 | 2166.8 | 4.15 | 7.91 | 34 |
| slowapi | user_tenant | default | 50 | 1 | 2 | 5.1 ± 0.7 | 13.9 ± 5.0 | 1.4 | 20.4 | 27.0% | 9080.5 | 4769.1 | 6171.8 | 4.04 | 21.33 | 4 |
| slowapi | api_key | default | 50 | 1 | 1 | 7.3 ± 0.0 | 14.6 ± 0.0 | 0.0 | 21.9 | 33.2% | 6933.6 | 4591.6 | 3493.5 | 2.00 | 33.86 | 4 |
| limits_direct | api_key | default | 50 | 1 | 1 | 9.0 ± 0.0 | 799.2 ± 0.0 | 0.0 | 808.2 | 1.1% | 2301.8 | 236.2 | 0.0 | 2.00 | 9.31 | 33 |
| redis_sdk | otp | otp | 50 | 1 | 2 | 16.7 ± 0.0 | 313.7 ± 10.5 | 0.0 | 330.3 | 5.1% | 697.7 | 639.7 | 0.0 | 11.95 | 7.58 | 28 |
| slowapi | otp | otp | 50 | 1 | 5 | 9.9 ± 3.9 | 0.3 ± 0.5 | 0.2 | 10.4 | 97.5% | 7781.8 | 3061.9 | 60002.9 | 8.34 | 23.91 | 1 |
| limits_direct | otp | otp | 50 | 1 | 3 | 16.7 ± 0.0 | 361.2 ± 35.2 | 0.0 | 377.9 | 4.4% | 696.4 | 625.2 | 0.0 | 6.42 | 9.22 | 25 |

## Identity workload profiles (dual IP+user, VUs=50, workers=1)

| candidate | mode | identity | vus | workers | n | RPS 2xx (mean±sd) | RPS 429 (mean±sd) | RPS err | RPS total | 2xx share | p95 2xx ms | p95 429 ms | p95 err ms | Redis ops/req | Redis us/call | app CPU% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| redis_sdk | dual | anonymous | 50 | 1 | 1 | 90.7 ± 0.0 | 0.0 ± 0.0 | 10.8 | 287.3 | 100.0% | 914.5 | 0.0 | 1243.0 | 8.02 | 8.31 | 37 |
| redis_sdk | dual | nat | 50 | 1 | 2 | 88.4 ± 3.6 | 41.5 ± 27.2 | 0.0 | 129.9 | 68.1% | 1392.2 | 211.8 | 0.0 | 6.85 | 12.46 | 27 |
| redis_sdk | dual | rotating_ip | 50 | 1 | 2 | 63.4 ± 9.8 | 98.4 ± 41.7 | 10.8 | 172.7 | 39.2% | 1396.2 | 431.2 | 1391.6 | 7.56 | 10.11 | 30 |
| slowapi | dual | anonymous | 50 | 1 | 2 | 19.8 ± 3.8 | 0.0 ± 0.0 | 3.9 | 66.7 | 100.0% | 4077.5 | 0.0 | 2695.6 | 1.46 | 18.66 | 7 |
| slowapi | dual | nat | 50 | 1 | 2 | 13.3 ± 1.9 | 0.0 ± 0.0 | 0.0 | 13.4 | 100.0% | 8179.5 | 0.0 | 3067.6 | 4.10 | 25.81 | 4 |
| slowapi | dual | rotating_ip | 50 | 1 | 2 | 15.8 ± 7.6 | 0.0 ± 0.0 | 0.5 | 16.3 | 100.0% | 6774.4 | 0.0 | 3056.8 | 4.07 | 25.86 | 5 |
| limits_direct | dual | anonymous | 50 | 1 | 2 | 109.5 ± 17.1 | 0.0 ± 0.0 | 8.3 | 334.7 | 100.0% | 828.9 | 0.0 | 1269.8 | 4.04 | 10.41 | 37 |
| limits_direct | dual | many_users | 50 | 1 | 1 | 119.9 ± 0.0 | 0.0 ± 0.0 | 0.0 | 119.9 | 100.0% | 991.5 | 0.0 | 0.0 | 4.05 | 14.18 | 31 |
| limits_direct | dual | nat | 50 | 1 | 2 | 98.8 ± 15.9 | 0.2 ± 0.2 | 0.0 | 99.0 | 99.8% | 1311.2 | 104.6 | 0.0 | 4.03 | 17.64 | 28 |
| limits_direct | dual | rotating_ip | 50 | 1 | 4 | 69.6 ± 16.3 | 126.1 ± 40.1 | 10.0 | 205.7 | 35.6% | 1367.4 | 286.2 | 587.8 | 4.02 | 11.88 | 31 |

## Concurrency sweep (ip mode, workers=1; VU=50 is in core)

| candidate | mode | identity | vus | workers | n | RPS 2xx (mean±sd) | RPS 429 (mean±sd) | RPS err | RPS total | 2xx share | p95 2xx ms | p95 429 ms | p95 err ms | Redis ops/req | Redis us/call | app CPU% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| redis_sdk | ip | default | 1 | 1 | 1 | 7.2 ± 0.0 | 0.0 ± 0.0 | 0.0 | 7.2 | 100.0% | 624.5 | 0.0 | 0.0 | 4.14 | 20.97 | 2 |
| redis_sdk | ip | default | 10 | 1 | 2 | 76.0 ± 46.1 | 0.0 ± 0.0 | 0.0 | 76.0 | 100.0% | 639.3 | 0.0 | 0.0 | 4.01 | 15.06 | 20 |
| redis_sdk | ip | default | 20 | 1 | 4 | 144.2 ± 46.3 | 0.0 ± 0.0 | 2.9 | 147.1 | 100.0% | 542.7 | 0.0 | 796.8 | 4.00 | 11.30 | 36 |
| redis_sdk | ip | default | 100 | 1 | 2 | 204.4 ± 0.4 | 0.0 ± 0.0 | 0.0 | 204.4 | 100.0% | 1068.4 | 0.0 | 0.0 | 4.00 | 9.40 | 49 |
| slowapi | ip | default | 10 | 1 | 3 | 30.7 ± 18.7 | 0.0 ± 0.0 | 0.0 | 30.7 | 100.0% | 1361.7 | 0.0 | 682.6 | 2.04 | 26.94 | 8 |
| slowapi | ip | default | 20 | 1 | 2 | 46.2 ± 14.1 | 0.0 ± 0.0 | 2.2 | 48.4 | 100.0% | 1287.3 | 0.0 | 832.2 | 2.01 | 19.61 | 12 |
| slowapi | ip | default | 100 | 1 | 1 | 59.9 ± 0.0 | 0.0 ± 0.0 | 0.2 | 60.2 | 100.0% | 3140.9 | 0.0 | 1061.0 | 2.02 | 17.87 | 14 |
| slowapi | ip | default | 250 | 1 | 2 | 30.0 ± 11.8 | 0.0 ± 0.0 | 2.6 | 32.6 | 100.0% | 15685.2 | 0.0 | 13733.3 | 1.93 | 26.42 | 9 |
| limits_direct | ip | default | 10 | 1 | 3 | 74.2 ± 33.8 | 0.0 ± 0.0 | 0.0 | 74.2 | 100.0% | 621.8 | 0.0 | 0.0 | 2.01 | 20.04 | 19 |
| limits_direct | ip | default | 20 | 1 | 1 | 188.7 ± 0.0 | 0.0 ± 0.0 | 0.3 | 189.0 | 100.0% | 435.0 | 0.0 | 635.1 | 2.00 | 14.56 | 44 |
| limits_direct | ip | default | 250 | 1 | 3 | 102.2 ± 13.1 | 0.0 ± 0.0 | 2.2 | 104.4 | 100.0% | 4960.6 | 0.0 | 397.7 | 1.98 | 20.03 | 28 |

## Worker scaling (ip mode except baseline off; VU=50)

| candidate | mode | identity | vus | workers | n | RPS 2xx (mean±sd) | RPS 429 (mean±sd) | RPS err | RPS total | 2xx share | p95 2xx ms | p95 429 ms | p95 err ms | Redis ops/req | Redis us/call | app CPU% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | off | default | 50 | 2 | 2 | 249.8 ± 16.6 | 0.0 ± 0.0 | 6.7 | 256.5 | 100.0% | 644.6 | 0.0 | 1018.1 | 0.00 | 0.00 | 58 |
| baseline | off | default | 50 | 4 | 3 | 514.6 ± 196.4 | 0.0 ± 0.0 | 21.4 | 536.0 | 100.0% | 388.5 | 0.0 | 1526.0 | 0.00 | 0.00 | 118 |
| redis_sdk | ip | default | 50 | 2 | 2 | 218.8 ± 54.5 | 342.9 ± 459.7 | 20.2 | 581.8 | 39.0% | 582.7 | 204.8 | 535.5 | 3.63 | 8.11 | 71 |
| redis_sdk | ip | default | 50 | 4 | 1 | 225.9 ± 0.0 | 687.9 ± 0.0 | 13.8 | 927.6 | 24.7% | 515.3 | 204.0 | 1025.2 | 3.35 | 7.30 | 85 |
| slowapi | ip | default | 50 | 2 | 1 | 85.2 ± 0.0 | 0.0 ± 0.0 | 0.1 | 85.3 | 100.0% | 1535.0 | 0.0 | 1232.0 | 2.01 | 19.94 | 20 |
| limits_direct | ip | default | 50 | 2 | 1 | 226.6 ± 0.0 | 1.5 ± 0.0 | 8.4 | 236.5 | 99.4% | 669.3 | 216.0 | 1055.3 | 2.00 | 15.14 | 59 |

## Repeatability and correctness

- Repeated groups: 35; RPS 2xx CV% mean 27.42, median 19.18, max 76.01; groups with CV ≤10%: 8/35.
- Deterministic correctness suite: 106 tests, 0 failures, 0 errors.
- Redis failure/recovery scenarios recorded: 26 rows in `validation-results/failures.md`.
