# Recommendations

Based on the implementation review, the correctness suite (89 passing tests),
and the measurements in [results.md](results.md) / [summary.md](summary.md).

## Pick: established engine + thin integration

Use **`limits` 5.8.0 via its async API** (`limits.aio.storage.RedisStorage` with
`implementation="redispy"` and `limits.aio.strategies.FixedWindowRateLimiter`)
wrapped in a small FastAPI dependency, as in `app/candidates/limits_direct.py`
(~60 lines). This is the best balance of correctness, async behavior, and
maintenance risk for this codebase:

- The engine (`limits`) is mature and already underpins SlowAPI; its fixed
  window is an atomic Lua script per rule (`evalsha`), with TTLs set on the
  counter.
- It is fully async on redis-py 7.4.1 with a shared explicit connection pool;
  it does not block the event loop the way SlowAPI's sync storage does.
- The glue is small, typed, and tested here: identity keys (`client_ip`,
  signed-user id with `anon:{ip}` fallback), explicit per-route scopes,
  sequential rule evaluation, 429 body, fail-open/closed policy.
- The measured overhead at 50 VUs is small on the no-rejection path: 844 RPS
  (`minimal`) and 764 RPS (`high`) vs 931 RPS baseline, with p95 2xx ≈101–111 ms
  vs 81 ms baseline (single run, shared host). `endpoint` (more rules) was
  slowest here at 607 RPS vs 725 SDK / 659 SlowAPI. Redis server time was
  ≈7–12 µs/call (`evalsha`+`incrby`).

Accept its known limits: separate rules are not atomic with each other, the
counter increments on rejected attempts too, and 429 headers/Retry-After are
not built in (add them in the glue if clients need them).

## When to pick `fastapi-redis-sdk` 0.10.0 instead

Choose the SDK directly if you want batteries included and can accept a young
dependency:

- Built-in `Retry-After` and `X-RateLimit-*` headers, fail-open/fail-closed
  policy, middleware/global limiter, and route dependencies.
- Best Redis path on Redis ≥ 8.8 via atomic `INCREX` + `PTTL` (~1–2.5 µs/call
  server-side here); it falls back to Lua after a one-time probe on older Redis.
- Under rejection load it is the fastest in `ip` (4076 vs 3268 limits / 964
  SlowAPI RPS) and `dual` (6064 vs 4360 / 1240); in `user`, `limits` direct was
  slightly higher (4113 vs 3643).

Watch out for: default global middleware runs before auth (use route
dependencies for per-user policies), default scope is the route template so
GET/POST on one path share a bucket unless scopes are explicit, and global +
route checks remain two non-atomic Redis calls. Pin the version and re-test on
upgrades (0.10.x API is still moving).

## When to keep SlowAPI 0.1.10

Keep it only if the project already uses it or strongly prefers decorator
syntax. In this benchmark it is the slowest under both normal and rejection
load:

- Sync `limits` Redis calls inside async decorators block the event loop;
  p95 latency and process CPU reflected that, and throughput on rejections was
  much lower than the other two.
- Install `slowapi` **without** `[redis]` and pair with `limits[redis]==5.8.0`
  so redis-py can be 7.x; its own extra pins `redis<4`.
- FastAPI 0.168 wraps `include_router` routes in `_IncludedRouter`, which
  `SlowAPIASGIMiddleware` skipped in our smoke test; we used `shared_limit`
  decorators for every mode. Re-check application limits after FastAPI
  upgrades.
- No 429 headers by default; fail-closed raises a 500 rather than 429;
  `swallow_errors=True` still returns 500 on decorated handlers because the
  wrapper reads `request.state.view_rate_limit` after a failed storage call.

## Do not build a custom limiter engine; do avoid two non-atomic rules

All three enforce exact quotas under concurrency. A custom engine is not
justified. If dual IP+user limits must be atomic (a request rejected by user
should not consume an IP slot), that requires a single Lua script or transaction
across both keys, which none of the default integrations do; current behavior
is documented in `results.md` and tested.

## Operational notes

- Pin `redis==7.4.1` while the SDK requires `redis>=7.2` and `limits[redis]`
  requires `redis<8`.
- Run Uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy CIDR>`; never
  trust arbitrary `X-Forwarded-For`, and never key users by an unsigned header.
- Use per-IP anonymous fallback (`anon:{ip}`), not a shared empty key.
- Keep Redis pools sized to worst-case in-flight limiter calls; when saturated,
  SDK/limits glue fail open and allow uncounted requests (correctness note in
  `results.md`).
- Monitor Redis memory/TTL hygiene and `slowlog`; verify client-side
  `Retry-After`/headers if you rely on them (SDK only by default).
