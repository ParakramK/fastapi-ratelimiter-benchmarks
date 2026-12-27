# FastAPI rate-limiting benchmark report

Measured on the local machine described below; every number comes from
`results/raw/` (raw JSON) and `summary.md` (aggregated tables), both
reproducible with `scripts/run_benchmarks.py` and `scripts/summarize.py`.

## A. Environment and methodology

- **Host**: macOS 27.3.1 arm64, Apple M5 (10 cores), 16 GB RAM.
- **Load generator / app**: k6 v2.4.0 and Uvicorn run natively on the host;
  PostgreSQL 18.7 and Redis 8.12.2 run in Docker Desktop containers on loopback.
  App and k6 share host CPU, so absolute throughput is host-bound (single Python
  event loop saturates ~1 core near 900 RPS).
- **Pinned versions**: Python 3.12.13, FastAPI 0.168.5, Uvicorn 0.58.0,
  SQLAlchemy 2.1.10, asyncpg 0.32.0, Pydantic 2.14.4,
  fastapi-redis-sdk 0.10.0, slowapi 0.1.10, limits 5.8.0, redis-py 7.4.1
  (see `pyproject.toml` / `uv.lock`).
- **Workload**: weighted mix `GET /products` 35%, `GET /users/me` 20%,
  `GET /orders` 20%, `POST /orders` 10%, `GET /dashboard` 15% (real DB reads and
  transactional writes). 100 signed users share 50 forwarded client IPs.
- **Isolation**: Postgres re-seeded and Redis flushed before each run; the
  readiness probe's counter is flushed before load starts; each run gets a fresh
  Uvicorn process and metrics directory.
- **Measured window**: only requests inside the k6 measurement window contribute
  to throughput/latency/counts. Warm-up and cooldown requests still hit the app
  and DB/Redis (kept in the environment counters as noted below).
- **Scenarios**: A baseline (`off`), B minimal (`minimal`, one 1M/min IP check),
  C per-IP 300/min shared (`ip`), D per-user 100/min (`user`), E dual IP+user
  independent (`dual`), F endpoint-specific (`endpoint`), G rejection
  performance from the 2xx/429 split of rejecting runs, H high-limit
  no-rejection (`high`). Exact policies are in `app/candidates/policy.py`.
- **Defaults**: candidates run with default strategy/config (SDK: global
  middleware + dependency, INCREX path on Redis 8.12.2, headers on; SlowAPI:
  fixed-window, `headers_enabled=False`, shared decorators; limits: async
  fixed-window). No candidate-specific tuning.

### Protocol and coverage (fast-tracked)

Deadline pressure meant the full protocol matrix (8 scenarios × 3 candidates ×
6 VU levels × 3 repeats × 160 s ≈ 17 h, plus worker sweeps) was shortened. Exact
protocols and coverage are recorded below and in `summary.md`:

| Tag | Purpose | VUs | Workers | Repeats | Warm-up / measure / cooldown |
|---|---|---|---|---|---|
| `core-fast` | A–F, H comparison at one load point, all candidates | 50 | 1 | 1 | 8 s / 20 s / 2 s |
| `vus-fast` | concurrency sweep of C/D/E (IP, user, dual) | 1, 10, 20, 100, 250 | 1 | 1 | 2 s / 5 s / 1 s |
| `workers-fast` | worker scaling of C (IP) + baseline | 50 | 1, 2, 4 | 1 | 3 s / 8 s / 1 s |

The VU sweep ran as 3 parallel jobs isolated by Postgres database (`bench_p1..3`)
and Redis DB (1..3); host CPU is shared (10 cores, each app ≈1 core) and its
Redis `commandstats` are server-wide (one Redis server), so VU-sweep Redis
per-call times are approximate. The worker sweep ran sequentially, so its Redis
command stats are clean. PostgreSQL `pg_stat_statements` is per database and
clean. Several `core-fast` attempts with empty measurement windows (and one
transient 30 s DB-pool stall on `limits_direct-high`) were re-run; all 19
`core-fast` runs used here have full 20 s windows and zero "other" responses.

Limitations of the shortening: single repeats (no confidence intervals),
20 s measurement for core and 5 s / 8 s for sweeps (short relative to the 60 s
fixed window; the 2–3 s warm-up does not exhaust quotas for low-VU runs), and
the sweep covers IP/user/dual modes only (minimal/endpoint/high are in
`core-fast` at 50 VUs only). Treat sweep and worker numbers as directional.
An earlier pass with an IP mapping bug (100 unique IPs instead of 50 shared IPs)
was discarded and re-measured; raw data under `results/raw/` is from the fixed
50-IP workload.

## B. Performance

<!-- PERF_TABLES_START -->
### Core comparison (VUs=50, 1 worker) — scenarios A–F, H

One `core-fast` run each. Scenario G is the 2xx/429 split shown in the rejecting rows (`ip`, `user`, `dual`).

| mode | candidate | n | RPS total (min–max) | RPS 2xx | RPS 429 | 2xx share | p50 2xx ms | p95 2xx ms | p99 2xx ms | p95 429 ms | app CPU % | loop p99 ms | pool max | Redis usec/call |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| off | baseline | 1 | 931 (931–931) | 931 | 0 | 100% | 52.0 | 81.2 | 96.5 | 0.0 | 99 | 25.1 | 20 | – |
| minimal | redis_sdk | 1 | 810 (810–810) | 810 | 0 | 100% | 58.9 | 104.1 | 135.9 | 0.0 | 99 | 28.9 | 20 | increx 2.23us, pttl 0.24us |
| minimal | slowapi | 1 | 671 (671–671) | 671 | 0 | 100% | 72.9 | 109.9 | 132.6 | 0.0 | 86 | 30.8 | 20 | evalsha 8.45us, expire 4.45us, incrby 1.08us |
| minimal | limits_direct | 1 | 844 (844–844) | 844 | 0 | 100% | 55.1 | 111.0 | 158.7 | 0.0 | 99 | 30.0 | 20 | evalsha 6.72us, expire 2.31us, incrby 0.88us |
| ip | redis_sdk | 1 | 4076 (4076–4076) | 433 | 3644 | 11% | 60.1 | 100.7 | 130.1 | 8.6 | 99 | 27.9 | 20 | increx 1.13us, pttl 0.22us |
| ip | slowapi | 1 | 964 (964–964) | 487 | 477 | 51% | 73.9 | 109.9 | 134.0 | 35.5 | 80 | 30.1 | 20 | evalsha 8.54us, expire 6.92us, incrby 1.07us |
| ip | limits_direct | 1 | 3268 (3268–3268) | 408 | 2861 | 12% | 53.4 | 102.6 | 139.6 | 24.2 | 98 | 22.8 | 20 | evalsha 7.04us, expire 3.63us, incrby 0.80us |
| user | redis_sdk | 1 | 3643 (3643–3643) | 188 | 3455 | 5% | 54.9 | 108.3 | 148.6 | 26.7 | 99 | 17.6 | 20 | increx 1.63us, pttl 0.34us |
| user | slowapi | 1 | 1420 (1420–1420) | 241 | 1179 | 17% | 74.5 | 111.9 | 136.0 | 34.5 | 74 | 31.1 | 20 | evalsha 7.68us, expire 5.08us, incrby 0.95us |
| user | limits_direct | 1 | 4113 (4113–4113) | 210 | 3903 | 5% | 59.6 | 120.2 | 160.3 | 25.1 | 98 | 24.8 | 20 | evalsha 7.78us, expire 4.43us, incrby 0.88us |
| dual | redis_sdk | 1 | 6064 (6064–6064) | 181 | 5882 | 3% | 62.5 | 92.4 | 105.3 | 13.0 | 99 | 24.1 | 20 | increx 1.04us, pttl 0.22us |
| dual | slowapi | 1 | 1240 (1240–1240) | 280 | 960 | 23% | 84.3 | 122.0 | 151.1 | 41.6 | 73 | 29.3 | 20 | evalsha 4.80us, expire 3.31us, incrby 0.63us |
| dual | limits_direct | 1 | 4360 (4360–4360) | 189 | 4171 | 4% | 61.0 | 84.6 | 96.0 | 24.2 | 99 | 23.5 | 20 | evalsha 7.62us, expire 3.03us, incrby 0.85us |
| endpoint | redis_sdk | 1 | 725 (725–725) | 725 | 0 | 100% | 67.2 | 108.7 | 138.0 | 0.0 | 99 | 35.9 | 20 | increx 1.52us, pttl 0.17us |
| endpoint | slowapi | 1 | 659 (659–659) | 659 | 0 | 100% | 73.9 | 111.5 | 137.3 | 0.0 | 82 | 29.3 | 20 | evalsha 5.88us, expire 2.31us, incrby 0.90us |
| endpoint | limits_direct | 1 | 607 (607–607) | 607 | 0 | 100% | 78.3 | 137.5 | 178.8 | 0.0 | 95 | 34.9 | 20 | evalsha 11.01us, expire 4.06us, incrby 1.68us |
| high | redis_sdk | 1 | 745 (745–745) | 745 | 0 | 100% | 65.7 | 104.7 | 130.7 | 0.0 | 99 | 22.9 | 20 | increx 1.38us, pttl 0.16us |
| high | slowapi | 1 | 646 (646–646) | 646 | 0 | 100% | 76.0 | 111.3 | 135.3 | 0.0 | 83 | 30.0 | 20 | evalsha 6.11us, expire 3.10us, incrby 0.96us |
| high | limits_direct | 1 | 764 (764–764) | 764 | 0 | 100% | 62.9 | 105.2 | 133.1 | 0.0 | 98 | 34.3 | 20 | evalsha 7.98us, expire 4.06us, incrby 1.15us |

### Concurrency sweep (1 worker; modes IP / user / dual)

2 s warm-up + 5 s measure; no quota is exhausted in this window at these VUs (5 s × ≈550 RPS < 50 IP × 300/min), so all requests are 2xx. Redis usec/call is server-wide across the 3 parallel mode jobs (approximate); throughput and latency are per run.

| mode | candidate | VUs | n | RPS total (min–max) | RPS 2xx | RPS 429 | 2xx share | p50 2xx ms | p95 2xx ms | p99 2xx ms | p95 429 ms | app CPU % | loop p99 ms | pool max | Redis usec/call |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ip | redis_sdk | 1 | 1 | 352 (352–352) | 352 | 0 | 100% | 2.5 | 4.2 | 5.0 | 0.0 | 54 | 1.3 | 1 | increx 1.41us, pttl 0.18us |
| ip | redis_sdk | 10 | 1 | 624 (624–624) | 624 | 0 | 100% | 15.3 | 22.7 | 33.9 | 0.0 | 96 | 4.8 | 9 | increx 2.20us, pttl 0.30us |
| ip | redis_sdk | 20 | 1 | 556 (556–556) | 556 | 0 | 100% | 34.5 | 52.0 | 69.3 | 0.0 | 96 | 17.3 | 19 | increx 2.30us, pttl 0.28us |
| ip | redis_sdk | 100 | 1 | 569 (569–569) | 569 | 0 | 100% | 170.8 | 336.8 | 484.5 | 0.0 | 96 | 34.5 | 20 | increx 2.20us, pttl 0.27us |
| ip | redis_sdk | 250 | 1 | 552 (552–552) | 552 | 0 | 100% | 441.8 | 1211.1 | 1634.1 | 0.0 | 95 | 61.7 | 20 | increx 2.29us, pttl 0.29us |
| ip | slowapi | 1 | 1 | 340 (340–340) | 340 | 0 | 100% | 2.7 | 4.4 | 4.9 | 0.0 | 52 | 0.9 | 1 | evalsha 8.07us, expire 1.97us, incrby 1.27us |
| ip | slowapi | 10 | 1 | 536 (536–536) | 536 | 0 | 100% | 17.9 | 25.3 | 40.9 | 0.0 | 83 | 14.6 | 10 | evalsha 10.04us, expire 3.03us, incrby 1.48us |
| ip | slowapi | 20 | 1 | 519 (519–519) | 519 | 0 | 100% | 36.8 | 52.7 | 70.0 | 0.0 | 83 | 32.4 | 19 | evalsha 10.20us, expire 2.98us, incrby 1.47us |
| ip | slowapi | 100 | 1 | 494 (494–494) | 494 | 0 | 100% | 199.9 | 340.1 | 395.5 | 0.0 | 84 | 39.0 | 20 | evalsha 9.99us, expire 2.02us, incrby 1.53us |
| ip | slowapi | 250 | 1 | 465 (465–465) | 465 | 0 | 100% | 541.0 | 1000.0 | 1326.6 | 0.0 | 83 | 50.7 | 20 | evalsha 10.15us, expire 3.08us, incrby 1.50us |
| ip | limits_direct | 1 | 1 | 275 (275–275) | 275 | 0 | 100% | 3.1 | 6.5 | 8.3 | 0.0 | 50 | 1.5 | 1 | evalsha 10.76us, expire 2.91us, incrby 1.53us |
| ip | limits_direct | 10 | 1 | 510 (510–510) | 510 | 0 | 100% | 18.2 | 32.0 | 47.8 | 0.0 | 92 | 17.5 | 10 | evalsha 12.21us, expire 3.49us, incrby 1.66us |
| ip | limits_direct | 20 | 1 | 597 (597–597) | 597 | 0 | 100% | 31.9 | 51.0 | 66.2 | 0.0 | 96 | 29.5 | 18 | evalsha 11.05us, expire 2.95us, incrby 1.52us |
| ip | limits_direct | 100 | 1 | 540 (540–540) | 540 | 0 | 100% | 166.1 | 486.0 | 636.7 | 0.0 | 93 | 21.2 | 20 | evalsha 11.63us, expire 3.67us, incrby 1.67us |
| ip | limits_direct | 250 | 1 | 580 (580–580) | 580 | 0 | 100% | 415.6 | 1184.7 | 1611.8 | 0.0 | 96 | 58.8 | 20 | evalsha 10.84us, expire 2.86us, incrby 1.57us |
| user | redis_sdk | 1 | 1 | 349 (349–349) | 349 | 0 | 100% | 2.6 | 4.3 | 5.0 | 0.0 | 54 | 1.2 | 1 | increx 1.41us, pttl 0.18us |
| user | redis_sdk | 10 | 1 | 628 (628–628) | 628 | 0 | 100% | 15.2 | 22.4 | 31.9 | 0.0 | 96 | 25.5 | 10 | increx 2.20us, pttl 0.30us |
| user | redis_sdk | 20 | 1 | 553 (553–553) | 553 | 0 | 100% | 34.6 | 48.6 | 69.6 | 0.0 | 96 | 33.5 | 19 | increx 2.30us, pttl 0.28us |
| user | redis_sdk | 100 | 1 | 564 (564–564) | 564 | 0 | 100% | 168.1 | 441.5 | 658.7 | 0.0 | 96 | 21.6 | 20 | increx 2.20us, pttl 0.27us |
| user | redis_sdk | 250 | 1 | 528 (528–528) | 528 | 0 | 100% | 452.2 | 1313.8 | 1892.5 | 0.0 | 96 | 41.2 | 20 | increx 2.29us, pttl 0.29us |
| user | slowapi | 1 | 1 | 339 (339–339) | 339 | 0 | 100% | 2.7 | 4.5 | 5.0 | 0.0 | 52 | 1.2 | 1 | evalsha 8.07us, expire 1.97us, incrby 1.27us |
| user | slowapi | 10 | 1 | 523 (523–523) | 523 | 0 | 100% | 18.5 | 26.0 | 38.3 | 0.0 | 84 | 21.7 | 10 | evalsha 10.04us, expire 3.03us, incrby 1.48us |
| user | slowapi | 20 | 1 | 519 (519–519) | 519 | 0 | 100% | 37.1 | 51.6 | 70.4 | 0.0 | 83 | 24.5 | 18 | evalsha 10.20us, expire 2.98us, incrby 1.47us |
| user | slowapi | 100 | 1 | 499 (499–499) | 499 | 0 | 100% | 197.1 | 337.4 | 393.2 | 0.0 | 84 | 39.4 | 20 | evalsha 9.99us, expire 2.02us, incrby 1.53us |
| user | slowapi | 250 | 1 | 475 (475–475) | 475 | 0 | 100% | 525.4 | 969.5 | 1253.8 | 0.0 | 83 | 45.9 | 20 | evalsha 10.15us, expire 3.08us, incrby 1.50us |
| user | limits_direct | 1 | 1 | 295 (295–295) | 295 | 0 | 100% | 3.1 | 5.4 | 7.2 | 0.0 | 51 | 2.0 | 1 | evalsha 10.45us, expire 2.91us, incrby 1.48us |
| user | limits_direct | 10 | 1 | 543 (543–543) | 543 | 0 | 100% | 17.0 | 29.1 | 44.0 | 0.0 | 92 | 16.7 | 10 | evalsha 11.87us, expire 3.49us, incrby 1.61us |
| user | limits_direct | 20 | 1 | 556 (556–556) | 556 | 0 | 100% | 33.7 | 55.4 | 76.2 | 0.0 | 95 | 16.7 | 19 | evalsha 10.96us, expire 2.95us, incrby 1.51us |
| user | limits_direct | 100 | 1 | 532 (532–532) | 532 | 0 | 100% | 177.2 | 407.8 | 561.9 | 0.0 | 94 | 55.0 | 20 | evalsha 11.63us, expire 3.67us, incrby 1.67us |
| user | limits_direct | 250 | 1 | 581 (581–581) | 581 | 0 | 100% | 422.7 | 1175.5 | 1638.6 | 0.0 | 96 | 31.7 | 20 | evalsha 10.84us, expire 2.86us, incrby 1.57us |
| dual | redis_sdk | 1 | 1 | 315 (315–315) | 315 | 0 | 100% | 2.9 | 4.6 | 5.3 | 0.0 | 53 | 1.2 | 1 | increx 1.41us, pttl 0.18us |
| dual | redis_sdk | 10 | 1 | 563 (563–563) | 563 | 0 | 100% | 17.0 | 24.5 | 34.9 | 0.0 | 96 | 21.6 | 10 | increx 2.20us, pttl 0.30us |
| dual | redis_sdk | 20 | 1 | 500 (500–500) | 500 | 0 | 100% | 38.3 | 56.8 | 72.9 | 0.0 | 96 | 20.2 | 16 | increx 2.30us, pttl 0.28us |
| dual | redis_sdk | 100 | 1 | 514 (514–514) | 514 | 0 | 100% | 190.0 | 301.7 | 352.6 | 0.0 | 96 | 37.9 | 20 | increx 2.20us, pttl 0.27us |
| dual | redis_sdk | 250 | 1 | 475 (475–475) | 475 | 0 | 100% | 519.4 | 963.9 | 1025.7 | 0.0 | 95 | 47.3 | 20 | increx 2.29us, pttl 0.29us |
| dual | slowapi | 1 | 1 | 303 (303–303) | 303 | 0 | 100% | 3.1 | 4.8 | 5.3 | 0.0 | 51 | 1.3 | 1 | evalsha 8.07us, expire 1.97us, incrby 1.27us |
| dual | slowapi | 10 | 1 | 436 (436–436) | 436 | 0 | 100% | 22.3 | 30.8 | 36.4 | 0.0 | 75 | 19.2 | 10 | evalsha 10.04us, expire 3.03us, incrby 1.48us |
| dual | slowapi | 20 | 1 | 421 (421–421) | 421 | 0 | 100% | 46.0 | 63.4 | 79.6 | 0.0 | 75 | 14.2 | 19 | evalsha 10.20us, expire 2.98us, incrby 1.47us |
| dual | slowapi | 100 | 1 | 403 (403–403) | 403 | 0 | 100% | 246.5 | 421.1 | 462.0 | 0.0 | 77 | 39.0 | 20 | evalsha 9.99us, expire 2.02us, incrby 1.53us |
| dual | slowapi | 250 | 1 | 390 (390–390) | 390 | 0 | 100% | 630.4 | 1214.0 | 1474.6 | 0.0 | 75 | 54.2 | 20 | evalsha 10.15us, expire 3.08us, incrby 1.50us |
| dual | limits_direct | 1 | 1 | 271 (271–271) | 271 | 0 | 100% | 3.3 | 5.8 | 7.4 | 0.0 | 49 | 1.2 | 1 | evalsha 10.45us, expire 2.91us, incrby 1.48us |
| dual | limits_direct | 10 | 1 | 506 (506–506) | 506 | 0 | 100% | 18.5 | 30.1 | 45.0 | 0.0 | 92 | 4.8 | 10 | evalsha 11.87us, expire 3.49us, incrby 1.61us |
| dual | limits_direct | 20 | 1 | 534 (534–534) | 534 | 0 | 100% | 35.7 | 55.4 | 69.5 | 0.0 | 95 | 23.5 | 20 | evalsha 10.96us, expire 2.95us, incrby 1.51us |
| dual | limits_direct | 100 | 1 | 503 (503–503) | 503 | 0 | 100% | 190.7 | 299.1 | 393.8 | 0.0 | 94 | 45.6 | 20 | evalsha 11.63us, expire 3.67us, incrby 1.67us |
| dual | limits_direct | 250 | 1 | 539 (539–539) | 539 | 0 | 100% | 471.5 | 861.3 | 917.7 | 0.0 | 96 | 50.0 | 20 | evalsha 10.84us, expire 2.86us, incrby 1.57us |

### Worker sweep (VUs=50, IP mode)

3 s warm-up + 8 s measure, sequential. `workers` is Uvicorn `--workers`.

| mode | candidate | workers | n | RPS total (min–max) | RPS 2xx | RPS 429 | 2xx share | p50 2xx ms | p95 2xx ms | p99 2xx ms | p95 429 ms | app CPU % | loop p99 ms | pool max | Redis usec/call |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| off | baseline | 1 | 1 | 933 (933–933) | 933 | 0 | 100% | 51.6 | 80.4 | 107.3 | 0.0 | 98 | 26.7 | 20 | – |
| off | baseline | 2 | 1 | 1584 (1584–1584) | 1584 | 0 | 100% | 29.9 | 46.5 | 58.6 | 0.0 | 194 | 21.1 | 20 | – |
| off | baseline | 4 | 1 | 2252 (2252–2252) | 2252 | 0 | 100% | 20.7 | 36.0 | 53.1 | 0.0 | 372 | 16.1 | 16 | – |
| ip | redis_sdk | 1 | 1 | 786 (786–786) | 786 | 0 | 100% | 59.4 | 110.7 | 151.1 | 0.0 | 98 | 26.5 | 20 | increx 2.10us, pttl 0.23us |
| ip | redis_sdk | 2 | 1 | 1310 (1310–1310) | 1310 | 0 | 100% | 36.0 | 59.1 | 71.9 | 0.0 | 193 | 22.2 | 20 | increx 2.01us, pttl 0.25us |
| ip | redis_sdk | 4 | 1 | 9151 (9151–9151) | 1150 | 8001 | 13% | 22.7 | 37.2 | 58.8 | 4.7 | 364 | 22.0 | 15 | increx 0.89us, pttl 0.18us |
| ip | slowapi | 1 | 1 | 678 (678–678) | 678 | 0 | 100% | 72.3 | 107.0 | 134.6 | 0.0 | 87 | 16.2 | 20 | evalsha 7.28us, expire 3.86us, incrby 0.99us |
| ip | slowapi | 2 | 1 | 1251 (1251–1251) | 1251 | 0 | 100% | 38.5 | 54.8 | 67.6 | 0.0 | 173 | 27.6 | 20 | evalsha 7.81us, expire 2.24us, incrby 1.06us |
| ip | slowapi | 4 | 1 | 3378 (3378–3378) | 1220 | 2158 | 36% | 25.4 | 38.5 | 53.8 | 10.4 | 311 | 19.7 | 14 | evalsha 8.01us, expire 3.14us, incrby 1.02us |
| ip | limits_direct | 1 | 1 | 774 (774–774) | 774 | 0 | 100% | 58.5 | 126.9 | 180.3 | 0.0 | 98 | 25.5 | 20 | evalsha 8.08us, expire 3.96us, incrby 1.09us |
| ip | limits_direct | 2 | 1 | 1192 (1192–1192) | 1192 | 0 | 100% | 39.8 | 63.8 | 80.4 | 0.0 | 191 | 18.1 | 20 | evalsha 12.36us, expire 2.86us, incrby 1.69us |
| ip | limits_direct | 4 | 1 | 7228 (7228–7228) | 1069 | 6159 | 15% | 22.6 | 34.0 | 56.7 | 6.4 | 364 | 26.5 | 13 | evalsha 7.03us, expire 1.92us, incrby 0.81us |

<!-- PERF_TABLES_END -->

## C. Correctness matrix

All 89 tests pass (`uv run pytest -q`, 3 min 58 s, real Postgres + Redis +
Uvicorn subprocesses). `P` = passes for all candidates; notes give per-candidate
differences.

| Check | Result | Notes |
|---|---|---|
| Baseline endpoints, auth, pagination/filters, transactional order create, totals | P | `tests/integration/test_endpoints.py` |
| Token signing/verification, tampered tokens, `X-User-Id` ignored | P | user identity only from HMAC token |
| Exact per-IP quota under concurrency (310 concurrent → 300×2xx + 10×429) | P | SDK, SlowAPI, limits direct |
| Per-IP quota shared across all routes and users | P | |
| Exact per-user quota under concurrency (110 → 100 + 10) | P | |
| Per-user quota shared across routes; independent users | P | |
| Dual IP+user independent counters, same/different IP/user, shared NAT, rotation | P | keys distinct; 4 users × 80 on one IP → 300 allowed (IP binds), user counters ≤100 |
| Anonymous fallback | P | `anon:{ip}` bucket per IP, never one shared empty key |
| Endpoint policies isolated, GET vs POST `/orders` separate | P | explicit scopes (`ep:GET:/orders`, `ep:POST:/orders`) |
| POST `/orders` user-only (not per-IP) | P | |
| Trusted proxy `X-Forwarded-For`, rightmost entry, untrusted peer ignored | P | Uvicorn `--proxy-headers` |
| Window expiry and positive TTLs, per backend | P | SDK INCREX, SlowAPI engine, limits async |
| HTTP dual keys distinct with TTL in (0, 60 s] | P | |
| Redis unreachable fail-open / fail-closed | P | see failure table |
| Redis paused (timeout) fail-open / fail-closed | P | |
| Redis restart recovery and shared counters | P | |
| Pool exhaustion behavior | P | see below |
| Multi-worker shared quota (1, 2, 4 workers) | P | plus sampler file per worker |
| 429 body/headers | P | differences below |
| Over-limit counter accounting | P | differences below |

Failure and semantic differences observed:

| Aspect | redis_sdk 0.10.0 | slowapi 0.1.10 | limits direct 5.8.0 |
|---|---|---|---|
| Unreachable Redis, default/open | 200 (fail-open default) | 500 default; `swallow_errors=True` still 500 via decorator bug* | 200 (glue fail-open) |
| Unreachable Redis, `RATE_FAIL_MODE=closed` | 429 with `Retry-After` | no native 429; 500 | 429 (glue) |
| 429 headers by default | `Retry-After`, `X-RateLimit-*` | none (`headers_enabled=False`) | none (not implemented in glue) |
| Counter after 310 requests vs limit 300 | 300 (INCREX UBOUND leaves counter unchanged) | 310 | 310 (`incr` then compare) |
| Dual rule order | IP (middleware) then user | IP then user (registration order) | IP then user |
| Dual counter after 150 same-user requests | IP 150, user 100 | IP 150, user 150 | IP 150, user 150 |
| Pool saturated at 5 conns, 60 concurrent | requests allowed uncounted (fail-open) | serial per worker, not exposed | allowed uncounted (fail-open) |

\* SlowAPI's async wrapper reads `request.state.view_rate_limit` after
`_check_request_limit`; when the storage call raises and `swallow_errors=True`,
that attribute was never set, so headers call raises → 500 even with headers
disabled.

Atomicity note for Scenario E: `limits`-based paths increment even when over
limit; SDK counts only allowed hits on the rejecting rule. In all three, IP and
user are two separate Redis round trips, so a request can pass IP and be
rejected by user after consuming an IP slot. They are independent counters, not
an atomic composite check.

## D. Database and Redis impact

<!-- DB_TABLES_START -->
### Database / Redis snapshot (selected VU=50 runs, 2xx+429 during full k6 run)

| candidate | mode | orders added | DB size MiB | Redis peak MiB | Redis top commands (calls, us/call) | top PG statements by total exec ms (calls, mean ms) |
|---|---|---|---|---|---|---|
| baseline | off | 2771 | 19.5 | 7.0 | – | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (9681, 0.22); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (4218, 0.16); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (2771, 0.09); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (2771, 0.07) |
| redis_sdk | minimal | 2511 | 19.3 | 7.0 | pttl 24326/0.24, increx 24326/2.23 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (8533, 0.19); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (3589, 0.16); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (2511, 0.10); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (2511, 0.08) |
| redis_sdk | endpoint | 2212 | 19.4 | 7.0 | pttl 30433/0.17, increx 30433/1.52 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (7587, 0.17); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (3280, 0.13); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (2212, 0.08); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (2212, 0.06) |
| slowapi | ip | 1473 | 19.3 | 7.0 | incrby 28038/1.07, evalsha 28038/8.54, expire 51/6.92 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (5275, 0.19); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (2213, 0.13); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (1473, 0.09); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (1473, 0.07) |
| limits_direct | ip | 1446 | 18.8 | 7.0 | incrby 81308/0.80, evalsha 81308/7.04, expire 51/3.63 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (5202, 0.17); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (2279, 0.10); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (1446, 0.07); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (1446, 0.05) |
| redis_sdk | ip | 1548 | 19.0 | 7.0 | pttl 104216/0.22, increx 104216/1.13 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (5272, 0.23); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (2186, 0.14); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (1548, 0.10); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (1548, 0.08) |
<!-- DB_TABLES_END -->

## E. Architecture and maintenance

- **fastapi-redis-sdk 0.10.0** (newest of the three): native middleware
  (`_GlobalLimiter`) and route dependency (`rate_limit`), `FastAPIRedis(app)`
  builder wraps the existing lifespan, typed `Rate` parser, `INCREX` atomic
  fast path on Redis ≥8.8 with automatic Lua fallback, built-in fail-open/closed
  and standard headers, request.state state. Scope defaults to route template so
  GET/POST `/orders` share a scope unless set explicitly. Weak points: very new
  project, default global middleware runs before auth (user identity must use
  dependencies — needed for `user` mode in this repo), middleware and route
  dependencies are sequential not atomic, `INCREX` path requires Redis 8.8+ for
  full benefit. Highest operational surface if you standardize on it.
- **slowapi 0.1.10** (mature but effectively legacy): decorator API requires a
  `request` parameter; uses synchronous `limits` Redis calls inside async
  wrappers (blocks the event loop while Redis responds; Redis latency ≈ app
  latency). Relies on `limits` 5.8.0 fixed-window. Its own `limits[redis]` extra
  pins `redis<4` and conflicts with SDK-era redis-py; install without extra.
  FastAPI 0.168 `include_router` wraps routes in `_IncludedRouter`, which
  `SlowAPIASGIMiddleware` skipped in smoke tests — global application limits only
  worked by switching every mode to `shared_limit` decorators. Fail-closed is a
  500 not 429, and `swallow_errors=True` is broken on decorated handlers.
- **limits 5.8.0 direct** (smallest engine, most glue): async strategies and
  Redis storage work well; needs `RedisStorage` `implementation="redispy"`
  (coredis is not installed by default). Our glue is ~60 lines (identity key
  functions, sequential rule loop, 429, fail-open/closed). No native FastAPI
  middleware/headers; every policy addition is code. `evalsha` Lua fixed window
  is atomic per rule and cheap (≈7–12 µs/call here); increments over-limit
  attempts.

Compatibility notes found while building:
1. `limits[redis] 5.8.0` needs `redis<8`; `fastapi-redis-sdk 0.10.0` needs
   `redis>=7.2`; one env pinned `redis==7.4.1`. Install `slowapi` without its
   extra.
2. SDK reads `REDIS_*` env names (`REDIS_URL`, `REDIS_MAX_CONNECTIONS`,
   `REDIS_SOCKET_TIMEOUT`, ...) and caches settings; they are set before app
   import in runner/tests.
3. Redis 8.12.2 supports `INCREX`; SDK tests confirmed `backend == "increx"` and
   the `increx`+`pttl` command stats. Earlier Redis versions fall back to Lua
   EVAL (not measured here).
4. Uvicorn must run with `--proxy-headers --forwarded-allow-ips=127.0.0.1` for
   the k6 forwarded IPs to be trusted; otherwise all traffic counts as
   127.0.0.1.

## F. Recommendation

**Established engine + thin integration** (limits 5.8.0 async, wrapped by a small
dependency) is the safest default: the limiter engine is mature and async, and
the glue is small and already tested here. Choose **fastapi-redis-sdk** directly
if you want built-in headers, fail policy, and dependency/middleware wiring and
can accept a young dependency (0.10.x) and Redis 8.8+ for its best path. Use
**SlowAPI** when a project already depends on it or needs its decorator syntax;
for new async FastAPI services its blocking sync Redis calls and FastAPI 0.168
middleware quirk are maintenance drag. Skip a custom limiter engine; if writing
glue, keep the direct `limits.aio` approach to ~60 lines as here.

## Decision guide vs options

| Option | When |
|---|---|
| Adopt fastapi-redis-sdk directly | New service, Redis 8.8+, want headers/429/fail policy out of the box, okay with young API |
| Established engine + thin integration (recommended) | Need stable `limits` engine with async Redis and full control of identity/fail/429 semantics |
| Reject all three / custom engine | Not justified; all three enforce correct quotas here |
