# FastAPI rate-limiting benchmark

A reproducible benchmark of three ways to add Redis-backed rate limiting to a
realistic async FastAPI app:

| Candidate | Version | Integration |
|---|---|---|
| `fastapi-redis-sdk` | 0.10.0 | native middleware / route dependencies |
| `slowapi` | 0.1.10 (with `limits[redis]` 5.8.0) | native decorators + `limits` fixed window |
| `limits` direct | 5.8.0 (`limits.aio`) | thin custom FastAPI dependency around `FixedWindowRateLimiter` |

All three share the same FastAPI handlers, SQLAlchemy/asyncpg/PostgreSQL data
layer, workload, Redis server, and k6 load generator. No custom limiter engine
is used; only the `limits` candidate has integration glue (key functions, rule
loop, fail policy, 429).

See [results.md](results.md) for measurements and the correctness matrix,
[summary.md](summary.md) for generated tables, and
[recommendations.md](recommendations.md) for the recommendation.

**Validation phase (5 repeats, 30/120/10 s, 300 runs):** see
[validation-results/README.md](validation-results/README.md) for layout,
isolation and configuration, [validation-results/report.md](validation-results/report.md)
for answers to the production-candidate questions, and
[validation-results/tables.md](validation-results/tables.md),
[repeatability.md](validation-results/repeatability.md),
[failures.md](validation-results/failures.md) and
[correctness.md](validation-results/correctness.md) for generated results.
Historical `results/raw/` (76 fast-track runs) was left untouched.

## Requirements

- macOS arm64 (benchmarked on Apple M5, 10 cores, 16 GB)
- Docker + Docker Compose
- [uv](https://docs.astral.sh/uv/) and [k6](https://k6.io/) v2.x

## Setup

```bash
uv sync --frozen
docker compose up -d          # Postgres 18.7 on 127.0.0.1:15432, Redis 8.12.2 on 127.0.0.1:6379
uv run python -m scripts.seed  # deterministic seed: 5000 users, 2000 products, 20000 orders, ~50k items
uv run python scripts/make_tokens.py
```

Redis uses host port **6379** because `fastapi-redis-sdk` reads `REDIS_URL` or
defaults to `redis://localhost:6379/0`; Postgres uses 15432 because host 5432
is commonly occupied. Both bind to loopback only.

## Running the app

```bash
CANDIDATE=redis_sdk RATE_MODE=ip uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 \
  --proxy-headers --forwarded-allow-ips 127.0.0.1
```

Environment variables (`app/config.py`):

| Variable | Default | Meaning |
|---|---|---|
| `CANDIDATE` | `baseline` | `baseline`, `redis_sdk`, `slowapi`, `limits_direct` |
| `RATE_MODE` | `off` | `off`, `minimal`, `ip`, `user`, `dual`, `ip_tenant`, `user_tenant`, `api_key`, `otp`, `endpoint`, `high` |
| `RATE_FAIL_MODE` | `open` | `open` or `closed` for SDK / direct `limits` |
| `SLOWAPI_SWALLOW_ERRORS` | `0` | SlowAPI `swallow_errors` switch |
| `DATABASE_URL` | `postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench` | |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | |
| `REDIS_MAX_CONNECTIONS` | `300` | per-process Redis pool size |
| `REDIS_SOCKET_TIMEOUT`, `REDIS_SOCKET_CONNECT_TIMEOUT` | `2.0` | seconds |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT` | `10`, `10`, `30` | SQLAlchemy pool |
| `AUTH_SECRET` | dev placeholder | HMAC secret for bearer tokens |
| `METRICS_DIR` | unset | enables out-of-band loop-lag / pool sampler |

Routes: `GET /products` (public), `GET /users/me`, `GET /orders`, `POST /orders`,
`GET /dashboard` (bearer token), `POST /otp/request` (mock SMS provider, no real
SMS). Bearer tokens are HMAC-SHA256 signed claims
`user_id.tenant_id.account_id.api_key_id.signature`; legacy `user_id.signature`
tokens still resolve with default claims. Identity is never taken from arbitrary
headers. OTP rules are IP 300/min + account 100/min + destination phone 20/min +
global spending budget 1000/min, all fail-closed; provider calls and prevented
calls are counted.

## Scenarios

| Mode | Rules per route |
|---|---|
| `off` (A) | no limiter |
| `minimal` (B) | one shared IP check on every route, 1,000,000/min |
| `ip` (C) | one shared IP check on every route, 300/min |
| `user` (D) | one shared user check on every route, 100/min (`anon:{ip}` fallback) |
| `dual` (E) | IP 300/min + user 100/min, both on every route, separate counters |
| `ip_tenant` | IP 300/min + signed tenant 200/min |
| `user_tenant` | signed user 100/min + signed tenant 200/min |
| `api_key` | signed API key 100/min (anonymous fallback per IP) |
| `otp` | `POST /otp/request` only: IP 300/min, account 100/min, destination phone 20/min, global budget 1000/min, all fail-closed |
| `endpoint` (F) | `GET /products` IP 300; `GET /users/me`, `GET /orders` IP 300 + user 100; `POST /orders`, `GET /dashboard` user 100; explicit per-route scopes |
| `high` (H) | same topology as `endpoint` with 1,000,000/min (no rejections) |

Scenario G (rejection performance) is measured from the 2xx/429 split of the
per-user (`user`) and other rejecting runs, not as a separate policy.

Candidate wiring:

- **baseline** – plain router.
- **redis_sdk** – `FastAPIRedis(app).lifespan()`; global middleware for
  `minimal`/`ip`/`dual` IP rule; `rate_limit(...)` dependencies for the rest
  (explicit scopes, SDK headers + `Retry-After` on by default).
- **slowapi** – `limiter.shared_limit(..., scope=..., shared=True)` decorators
  for every mode. `SlowAPIASGIMiddleware` application limits were not used
  because FastAPI 0.168 wraps `include_router` routes in `_IncludedRouter`,
  which the middleware does not walk (it silently skipped every route in a
  smoke test).
- **limits_direct** – one dependency per rule using `limits.aio` `RedisStorage`
  (`implementation="redispy"`, shared explicit redis-py pool) and
  `FixedWindowRateLimiter`; rules run sequentially and stop at the first
  rejection; storage errors follow `RATE_FAIL_MODE`.

## Tests

```bash
uv run pytest -q                      # 106 tests, needs Postgres + Redis containers
uv run pytest -q -m "not integration" # unit only
```

Correctness tests start real Uvicorn subprocesses per candidate and cover exact
quotas under concurrency, shared/independent IP + user buckets, anonymous
fallback, untrusted `X-Forwarded-For`, trusted proxy rightmost entry, expiry and
TTL, multi-worker sharing, Redis unreachable / paused / restarted, fail-open vs
fail-closed, pool exhaustion, 429 headers, counter accounting, signed tenant /
account / API-key claims, shared tenant and API-key buckets, header spoofing,
and OTP provider-call / concurrency-exact / fail-closed budget behaviour.

## Benchmarks

One 160 s run = 30 s warm-up + 120 s measurement + 10 s cooldown, at constant
VUs on the weighted mix `GET /products` 35%, `GET /users/me` 20%,
`GET /orders` 20%, `POST /orders` 10%, `GET /dashboard` 15%. 100 signed users
share 50 simulated client IPs; every request carries its signed bearer token
and forwarded IP. The database is re-seeded and Redis flushed before every run.
Only requests inside the 120 s window are reported by the custom k6 metrics.

```bash
uv run python scripts/run_benchmarks.py --tag core-full \
  --candidates baseline,redis_sdk,slowapi,limits_direct \
  --modes minimal,ip,user,dual,endpoint,high \
  --vus 50 --workers 1 --repeats 3 --warmup 30 --measure 120 --cooldown 10
```

Raw output is under `results/raw/<tag>/<candidate>-<mode>-v<vus>-w<workers>-r<repeat>/`
(`result.json` plus `summary.json`, logs, per-worker sampler files).
`uv run python scripts/summarize.py` writes `summary.md` and fills the tables
in `results.md`. The shortened fast-track matrix used for `results.md` is in
`scripts/fasttrack.sh`.

Out-of-band metrics per run: k6 2xx/429/other counts, throughput and latency;
uvicorn process-tree CPU and RSS sampled each second; per-worker event-loop lag
and SQLAlchemy pool high-water marks; Redis `commandstats`; PostgreSQL
`pg_stat_statements`; Docker stats snapshot.

Validation phase (5 repeats, 30/120/10 s, 4 isolated lanes, 300 runs) is
reproduced with:

```bash
uv run python scripts/run_validation_matrix.py
uv run python scripts/validate_failures.py
uv run pytest -q --junitxml=validation-results/machine-readable/correctness.xml
uv run python scripts/validation_report.py
uv run python scripts/summarize.py      # appends the validation section to summary.md
```

See `validation-results/README.md` for the matrix, 4-lane isolation and
per-run/per-worker pool configuration.

## Project layout

```
app/config.py            environment settings
app/common/              auth, ORM models, schemas, async DB pool, sampler
app/routers/             shared FastAPI handlers + router factory
app/candidates/          policy + baseline/redis_sdk/slowapi/limits_direct wiring
k6/workload.js           parameterized k6 workload and measure-window metrics
scripts/seed.py          deterministic Postgres seed
scripts/make_tokens.py   writes k6/data/users.json, identities.json and products.json
scripts/collect_metrics.py  Redis/Postgres/Docker snapshots
scripts/run_benchmarks.py   run matrix, process monitor, raw JSON
scripts/summarize.py     aggregate raw results into Markdown
scripts/run_validation_matrix.py  validation matrix (4 isolated lanes)
scripts/validate_failures.py   Redis failure/recovery validation
scripts/validation_report.py   validation aggregates + tables
tests/                   unit + integration correctness tests
validation-results/      additive validation raw/machine-readable/report outputs
migrations/001_schema.sql
```
