# Redis failure and recovery validation

Generated from `validation-results/machine-readable/failures.json` (26 rows).

Notes:

- RATE_FAIL_MODE selects fail-open/closed for SDK and direct limits.
- SlowAPI has no native fail-closed 429; a Redis error propagates as HTTP 500 before the handler.
- OTP rules set fail_closed per rule, so fail mode open still rejects on Redis errors.

## Outcome matrix

| scenario | candidate | fail mode | workers | 2xx | 429 | 4xx | 5xx | transport err | latency mean / p95 / max ms | provider calls | redis up ms | app recovered ms | quota after recovery | extra |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| unavailable_before_startup | redis_sdk | open | 1 | 5 | 0 | 0 | 0 | 0 | 26.47//34.78 | – | – | – | – | – |
| unavailable_before_startup | redis_sdk | closed | 1 | 0 | 5 | 0 | 0 | 0 | 8.31//9.26 | – | – | – | – | – |
| unavailable_before_startup | slowapi | default (swallow_errors=0) | 1 | 0 | 0 | 0 | 5 | 0 | 9.37//12.57 | – | – | – | – | – |
| unavailable_before_startup | slowapi | swallow_errors=1 | 1 | 0 | 0 | 0 | 5 | 0 | 24.93//28.68 | – | – | – | – | – |
| unavailable_before_startup | limits_direct | open | 1 | 5 | 0 | 0 | 0 | 0 | 22.38//24.74 | – | – | – | – | – |
| unavailable_before_startup | limits_direct | closed | 1 | 0 | 5 | 0 | 0 | 0 | 8.7//9.99 | – | – | – | – | – |
| otp_fail_closed_redis_unavailable | redis_sdk | open (per-rule fail_closed) | 1 | 0 | 1 | 0 | 0 | 0 | 9.81//9.81 | 0 | – | – | – | – |
| otp_healthy_reference | redis_sdk | open (per-rule fail_closed) | 1 | 1 | 0 | 0 | 0 | 0 | 12.89//12.89 | 1 | – | – | – | – |
| otp_fail_closed_redis_unavailable | slowapi | open (per-rule fail_closed) | 1 | 0 | 0 | 0 | 1 | 0 | 6.6//6.6 | 0 | – | – | – | – |
| otp_healthy_reference | slowapi | open (per-rule fail_closed) | 1 | 1 | 0 | 0 | 0 | 0 | 12.43//12.43 | 1 | – | – | – | – |
| otp_fail_closed_redis_unavailable | limits_direct | open (per-rule fail_closed) | 1 | 0 | 1 | 0 | 0 | 0 | 8.15//8.15 | 0 | – | – | – | – |
| otp_healthy_reference | limits_direct | open (per-rule fail_closed) | 1 | 1 | 0 | 0 | 0 | 0 | 10.42//10.42 | 1 | – | – | – | – |
| redis_paused_timeout | redis_sdk | open | 1 | 1 | 0 | 0 | 0 | 0 | 314.54//314.54 | – | – | – | – | warmup 200 |
| redis_paused_timeout | redis_sdk | closed | 1 | 0 | 1 | 0 | 0 | 0 | 307.37//307.37 | – | – | – | – | warmup 200 |
| redis_paused_timeout | slowapi | default (swallow_errors=0) | 1 | 0 | 0 | 0 | 1 | 0 | 308.38//308.38 | – | – | – | – | warmup 200 |
| redis_paused_timeout | slowapi | swallow_errors=1 | 1 | 0 | 0 | 0 | 1 | 0 | 311.14//311.14 | – | – | – | – | warmup 200 |
| redis_paused_timeout | limits_direct | open | 1 | 1 | 0 | 0 | 0 | 0 | 310.99//310.99 | – | – | – | – | warmup 200 |
| redis_paused_timeout | limits_direct | closed | 1 | 0 | 1 | 0 | 0 | 0 | 305.99//305.99 | – | – | – | – | warmup 200 |
| redis_outage_during_traffic_w1 | redis_sdk | open | 1 | 12 | 0 | 0 | 0 | 0 | 65.18//71.21 | – | 173.75 | 356.81 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_outage_during_traffic_w1 | slowapi | open | 1 | 0 | 0 | 0 | 12 | 0 | 34.97//51.08 | – | 115.05 | 295.12 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_outage_during_traffic_w1 | limits_direct | open | 1 | 12 | 0 | 0 | 0 | 0 | 56.67//62.32 | – | 109.16 | 256.24 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_outage_during_traffic_w4 | redis_sdk | open | 4 | 12 | 0 | 0 | 0 | 0 | 55.27//70.88 | – | 116.44 | 307.7 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_outage_during_traffic_w4 | slowapi | open | 4 | 0 | 0 | 0 | 12 | 0 | 26.95//36.57 | – | 115.24 | 284.94 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_outage_during_traffic_w4 | limits_direct | open | 4 | 12 | 0 | 0 | 0 | 0 | 64.37//74.67 | – | 117.64 | 283.57 | 300 2xx / 5 429 / other [] | probe status 200 |
| redis_pool_exhaustion_fail_open | redis_sdk | open | 1 | 305 | 0 | 0 | 0 | 0 | // | – | – | – | – | accepted 365 vs 300 exact; overshoot 65; first {'2xx': 60, '429': 0, 'other_4xx': 0, '5xx': 0, 'transport_errors': 0}; second {'2xx': 305, '429': 0, 'other_4xx': 0, '5xx': 0, 'transport_errors': 0} |
| redis_pool_exhaustion_fail_open | limits_direct | open | 1 | 305 | 0 | 0 | 0 | 0 | // | – | – | – | – | accepted 365 vs 300 exact; overshoot 65; first {'2xx': 60, '429': 0, 'other_4xx': 0, '5xx': 0, 'transport_errors': 0}; second {'2xx': 305, '429': 0, 'other_4xx': 0, '5xx': 0, 'transport_errors': 0} |
