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

Limitations of the shortening: single repeats (no confidence intervals),
20 s measurement for core and 5 s / 8 s for sweeps (short relative to the 60 s
fixed window; the 2–3 s warm-up does not exhaust quotas for low-VU runs), and
the sweep covers IP/user/dual modes only (minimal/endpoint/high are in
`core-fast` at 50 VUs only). Treat sweep and worker numbers as directional.
An earlier pass with an IP mapping bug (100 unique IPs instead of 50 shared IPs)
was discarded and re-measured; raw data under `results/raw/` is from the fixed
50-IP workload.

## B. Performance

{{PERF_TABLES}}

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

{{DB_TABLES}}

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
  Redis storage work well; needs Redis RedisStorage `implementation="redispy"`
  (coredis is not installed by default). Our glue is ~60 lines (identity key
  functions, sequential rule loop, 429, fail-open/closed). No native FastAPI
  middleware/headers; every policy addition is code. `evalsha` Lua fixed window
  is atomic per rule and cheap; increments over-limit attempts.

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
