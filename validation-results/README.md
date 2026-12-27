# Validation phase results

This directory is additive to the original benchmark in `results/raw/` (76
single-repeat runs); nothing under `results/raw/` was overwritten. See
[report.md](report.md) for the validation report that answers the production
candidate questions, and `../results.md` for the original fast-track results.

## Layout

| Path | Contents |
|---|---|
| `raw/<tag>/<run>/` | Per-run raw output: `result.json` (all captured metrics), `summary.json`, `k6_raw_metrics.json`, `k6_console.log`, `uvicorn.log`, per-worker `metrics/app-*.json` |
| `logs/lane*.log`, `logs/matrix.log` | Runner stdout/stderr for each of the 4 parallel lanes |
| `machine-readable/runs.json` | Flattened per-run metrics (one object per run) |
| `machine-readable/aggregates.json` | Per-group mean/median/stdev/min/max/CV and command breakdown |
| `machine-readable/repeatability.json` | Across-repeat variability per group and summary |
| `machine-readable/resources.json` | CPU/RSS/loop-lag/DB-pool/Redis-pool/Redis-vs-Postgres comparison |
| `machine-readable/otp.json` | OTP accepted/prevented/provider-call reconciliation |
| `machine-readable/environment.json` | Host, runtime and pinned library versions |
| `machine-readable/failures.json` | Redis unavailable/pause/outage/pool-exhaustion/OTP failure outcomes |
| `machine-readable/correctness.xml`, `correctness.json` | Pytest JUnit XML and parsed results (106 tests) |
| `tables.md` | Aggregated performance, distribution, latency, Redis-cost, resource and OTP tables |
| `repeatability.md` | Repeatability analysis (CV per group and worst groups) |
| `failures.md` | Redis failure/recovery outcome matrix |
| `correctness.md` | Correctness test summary |

## Protocol and matrix

Every validation run uses the full protocol: **30 s warm-up + 120 s measurement
+ 10 s cooldown**, 5 repeats per configuration group, one request per k6 VU
iteration (no sleeps). Only requests inside the 120 s measurement window feed
the 2xx/429/4xx/5xx/timeout counts and latency trends; whole-run counters
reconcile Redis command counts and OTP provider calls.

60 configuration groups × 5 repeats = **300 runs**:

| Tag | VUs | Workers | Groups | Purpose |
|---|---|---|---|---|
| `core` | 50 | 1 | 25 | baseline `off`; `minimal` overhead for all 3 candidates; `ip`, `user`, `dual`, `ip_tenant`, `user_tenant`, `api_key`, `otp` each for the 3 candidates |
| `identity` | 50 | 1 | 12 | `dual` mode under identity profiles `nat`, `many_users`, `rotating_ip`, `anonymous` × 3 candidates |
| `vus` | 1, 10, 20, 50, 100, 250 | 1 | 15 + VU=50 in `core` | concurrency sweep, `ip` mode × 3 candidates; VU=50 rows are the `core` `ip` groups |
| `workers` | 50 | 1, 2, 4 | 8 + w=1 in `core` | worker scaling, `ip` mode × 3 candidates and baseline; w=1 baseline is `core` `off`, w=1 candidates are `core` `ip` |

VUs=50, workers=1 rows therefore serve both their core comparison and the
VU/worker sweep reference points; each is still repeated 5 times.

## Isolation and infrastructure

- **Parallelism**: 4 lanes, 15 groups × 5 repeats each. Each lane has its own
  Postgres database (`bench_p1..bench_p4` in the same `bench-postgres`
  container), its own Redis server, its own Uvicorn process(es), and its own
  k6 process. Lane 1 uses the compose `bench-redis` (port 6379); lanes 2–4 use
  extra `redis:8.12.2-trixie` containers with the identical `infra/redis.conf`
  on ports 6380–6382. Redis `commandstats` are per-lane server and therefore
  not polluted by other lanes; PostgreSQL `pg_stat_statements` is per database.
- **CPU sharing**: all 4 lanes, plus Postgres and 4 Redis containers, share the
  same host (Apple M5, 10 cores, 16 GB RAM; Docker Desktop VM reports 10 CPUs,
  8 GB RAM). Absolute throughput is lower than the sequential historical runs
  and lane CPU contention is part of the repeatability spread; comparisons are
  between groups measured under the same 4-lane conditions. Worker sweep rows
  with 2–4 Uvicorn workers use more cores than w=1 and share the host with the
  other lanes; this is documented and applies equally to all candidates.
- **Per-run reset**: Postgres re-seeded and Redis flushed + `CONFIG RESETSTAT`
  before every run, readiness probe flushed before load starts, fresh Uvicorn
  process and metrics directory per run.
- **App configuration** (identical across candidates unless noted):
  - `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=10`, `DB_POOL_TIMEOUT=30` per process
    (potential 20 workers-connections per worker; 80 for 4 workers).
  - `REDIS_MAX_CONNECTIONS=300` per process, `REDIS_SOCKET_TIMEOUT=2.0`,
    `REDIS_SOCKET_CONNECT_TIMEOUT=2.0`; 300 lazy connections per worker (min 0,
    no minimum-pool setting in redis-py). With 4 workers potential = 1200 >
    Redis `maxclients=1000`; actual concurrency is bounded by 50 k6 VUs, so
    this does not exhaust `maxclients` in the sweep; pool high-water marks are
    recorded per worker.
  - Postgres: `max_connections=300`, `shared_buffers=256MB`,
    `pg_stat_statements` + `track_io_timing=on`.
  - Redis: `maxclients=1000`, `maxmemory=512mb`, `maxmemory-policy=noeviction`,
    `appendonly yes`, `appendfsync everysec`, `timeout 0`.
  - Uvicorn: `--proxy-headers --forwarded-allow-ips 127.0.0.1`; all clients in
    the benchmark connect via loopback as the trusted proxy.
- **Pool-exhaustion guard**: at VU=50, Redis concurrency is at most 50 in-flight
  requests against 300 connections; at VU=250 (w=1) it is at most 250 against
  300. DB pool (20) is intentionally smaller and can queue (`p95` reflects it),
  not a hidden limiter-pool exhaustion benchmark. Failure tests intentionally
  set `REDIS_MAX_CONNECTIONS=5` to exercise pool exhaustion.

## Metrics captured

Per run, in the measurement window: accepted RPS (2xx), rejected RPS (429),
error RPS (5xx/timeouts/unexpected non-4xx), other-4xx RPS, total RPS; counts
of 2xx, 429, other 4xx, 5xx, timeouts; p50/p90/p95/p99/max latency for 2xx,
429, error and other responses; per-endpoint mix; iterations. Across repeats:
mean, median, sample stdev, min, max, CV%.

Out-of-band: Uvicorn process-tree CPU% and RSS (whole run and measurement
slice; sampled each second), per-worker event-loop lag p95/p99/max, SQLAlchemy
DB pool high-water marks, Redis pool high-water marks (in-use, peak created,
max connections 300) for async SDK/limits and sync SlowAPI, Redis
`commandstats` calls and usec/call (per-lane server), Redis memory/clients/
rejected connections/evictions, PostgreSQL `pg_stat_statements` calls, total/
mean query latency and top statements, Docker CPU/memory snapshot.

Redis ops/request = sum of reported Redis command calls / all k6 iterations
(warm-up + measure + cooldown). Because multi-key rules are sequential and stop
at the first rejection, this is observed server ops per request, not a fixed
rule count. Redis latency is the server `usec_per_call` per command and a
call-weighted mean; limits/SlowAPI Lua calls also show the internal `incrby`/
`expire` commands they execute.

## Identities, auth, proxies, OTP

- **Server-verified auth**: bearer token is `user_id.tenant_id.account_id.
  api_key_id.hmac_sha256` over all claims (legacy 2-part `user_id.hmac` tokens
  still accepted with default claims). `X-User-Id`, `X-Tenant-Id`, `X-Api-Key`
  are ignored by the app and only used by correctness tests to attempt spoofing.
- **Defaults for generated identities** (1000 identities in
  `k6/data/identities.json`): `tenant_id = (user_id - 1) // 50 + 1` (20
  tenants, 50 users each); `account_id = user_id`; `api_key_id = ((user_id - 1)
  // 10) % 5 + 1` (5 keys, 200 users per key across 1000 identities).
- **Client IP**: ASGI `request.client.host`, rewritten by Uvicorn
  `ProxyHeadersMiddleware` only when the peer is in `--forwarded-allow-ips`;
  the rightmost `X-Forwarded-For` entry is used, spoofed left entries do not
  open new buckets, and an untrusted peer's `X-Forwarded-For` is ignored.
  Anonymous requests use `anon:{client_ip}` so they are never pooled into a
  shared empty key.
- **k6 profiles**: `default` = 100 users sharing 50 IPs (NAT, rotating per
  iteration); `nat` = 1000 users behind 20 IPs; `many_users` = 1000 users each
  on its own IP; `rotating_ip` = one stable user per VU changing IP every
  request; `anonymous` = no token, unique IP per slot; `tenants`/`api_keys`/
  `mixed` available for targeted runs; `otp` = 1000 accounts, 200 destinations,
  200 IPs, workload `otp` only.
- **OTP** (`POST /otp/request?phone=...`): mocked provider increments an in-app
  counter (no real SMS/cost). Rules in mode `otp`, evaluated sequentially in
  order: IP 300/min, account 100/min, destination 20/min, global spending
  budget 1000/min; each rule has `fail_closed=True`. The provider is called
  only after all four rules pass. Rejections before the provider are counted as
  prevented calls. Multi-key checks are separate Redis operations (not one
  atomic transaction): a request rejected by a later rule still consumed the
  earlier counters; SDK's INCREX leaves over-limit counts unchanged while
  limits/SlowAPI increment before comparing, so rejected counters differ as
  documented. Destination identity comes from the query phone value and cannot
  be bypassed by changing IP/user/key/client headers.
- **Rate-limit modes added for validation**: `ip_tenant` (IP 300 + tenant 200,
  global IP via SDK middleware for SDK), `user_tenant` (user 100 + tenant 200),
  `api_key` (key 100), `otp` (four rules above on OTP route only). Existing
  modes `off`, `minimal`, `ip`, `user`, `dual`, `endpoint`, `high` unchanged.
- **Retry-After**: SDK emits `Retry-After`, `X-RateLimit-Limit/Remaining/Reset`
  (bound 1–60 s, non-increasing while quota remains exhausted; verified).
  SlowAPI defaults `headers_enabled=False` and limits direct is a bare
  dependency, so neither emits Retry-After; documented rather than patched.

## Failure semantics (tested with real Redis control)

- **Redis unavailable before startup / during traffic**:
  SDK failure mode via `RATE_FAIL_MODE=open` (allows uncounted requests) or
  `closed` (returns 429 with SDK headers); direct limits glue maps storage
  errors to continue (open) or 429 (closed); SlowAPI raises HTTP 500 before the
  handler (both `swallow_errors=0` and `1` — the `swallow_errors` bug on
  decorated routes remains). OTP rules fail closed per rule even with global
  mode open: SDK/limits 429, SlowAPI 500, provider calls 0.
- **Timeout** (paused Redis): request waits ~socket timeout (0.3 s in tests)
  then follows the same fail-open/fail-closed policy. Independent OTP rows
  verify fail-closed with 0 provider calls.
- **Outage and recovery**: Redis stopped during 12 concurrent requests, then
  started. Recorded status, latency, Redis-up and app-recovery time; run for
  fail-open and fail-closed (SDK / direct limits) and SlowAPI default, each at
  1 and 4 Uvicorn workers. After recovery a fresh Redis flush and 305-request
  burst verifies exact 300/5 quota for 1 and 4 workers; multi-worker recovery
  waits until a fresh request creates a limiter key before the quota burst.
- **Pool exhaustion** (`REDIS_MAX_CONNECTIONS=5`, 60 concurrent then 305):
  fail-open and fail-closed rows for SDK/limits with latency, overshoot and
  exact-quota comparison; plus OTP pool-exhaustion rows checking fail-closed
  statuses and provider calls == accepted requests. SlowAPI is sync and never
  more than 1 in flight per worker.

## Reproduce

```bash
docker compose up -d
uv run python -m scripts.seed
uv run python scripts/make_tokens.py
uv run python scripts/run_validation_matrix.py            # 300 runs, 4 lanes, ~3.5 h
uv run python scripts/validate_failures.py                # Redis failure matrix
uv run pytest -q --junitxml=validation-results/machine-readable/correctness.xml
uv run python scripts/validation_report.py                # tables + machine-readable aggregates
```

`scripts/run_validation_matrix.py` removes its extra lane Redis containers on
exit; `bench-postgres` and `bench-redis` are left running. Historical
`scripts/fasttrack.sh`/`scripts/run_benchmarks.py` default output root remains
`results/raw/`.
