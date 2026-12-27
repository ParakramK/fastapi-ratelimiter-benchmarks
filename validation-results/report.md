# Validation report (partial matrix, available data)

Status at 2026-12-27 12:55 local:

- Validation matrix: **101 / 300 runs completed**, **47 / 60 groups** (35 groups have 2–5 repeats, 25 have 1); 199 runs failed during seeding with Postgres `TooManyConnectionsError` because 50 lanes shared `max_connections=300`. Protocol was 30 s warm-up + 120 s measurement + 10 s cooldown on Alpine `redis:7-alpine` (Redis 7.4.12) + `postgres:alpine` (18.6), 50 lanes on 10 host cores. Raw results in `validation-results/raw/`.
- Historical fast-track benchmark: 76 runs in `results/raw/` (short 8/20/2, 2/5/1, 3/8/1 s protocol, Redis 8.12.2, Redis>=8.8 SDK `INCREX` path). Used as the stable cross-check because the partial matrix is heavily oversubscribed and below the 5-repeat requirement.
- Correctness: 106 tests passed, 0 failed (JUnit XML in `machine-readable/correctness.xml`); this run was against the preceding Redis 8.12.2 / Postgres 18.7 infra, not rerun after the Alpine switch.
- Failure suite: 26 scenarios in `failures.md` / `machine-readable/failures.json`; also recorded on the preceding Redis 8.12.2 / Postgres 18.7 infra, not rerun on Alpine.
- Infrastructure cleanup: all benchmark containers and `rate-limiter-benchmarks_*` volumes/network removed after measurement; `guard-bench-redis` was pre-existing and left in place.

## Answers

### 1. Lowest overhead vs baseline

Historical no-rejection modes (50 VUs, 1 worker): baseline **931 RPS**, p95 2xx 81.2 ms; `limits_direct` **844 RPS** (`minimal`) / **764 RPS** (`high`), p95 101–111 ms; `fastapi-redis-sdk` **810** / **745 RPS**, p95 104–105 ms; `slowapi` **671** / **646 RPS**, p95 110–111 ms. Absolute throughput loss vs baseline: limits ≈ **9–18%**, SDK ≈ **13–20%**, SlowAPI ≈ **28–31%**.

Partial Alpine matrix is contention-limited (e.g. `dual` default: limits **94.1 RPS 2xx**, SDK **88.9**, SlowAPI **13.6**), but has the same ordering. `slowapi` also shows huge loop-lag spikes (p99 ≈ 1.0–2.8 s in core/identity, up to 13.5 s in OTP) because its sync Redis calls block the event loop; SDK/limits are ~0.1–0.5 s under the same 50-lane load.

**Winner: `limits_direct`** narrowly; SDK close behind. SlowAPI clearly highest overhead.

### 2. Best successful throughput

Historical accepted 2xx RPS by mode: `limits_direct` wins `minimal` (844 vs SDK 810), `user` (210 vs 188), `dual` (189 vs 181), `high` (764 vs 745); SDK wins `ip` (433 vs 408) and `endpoint` (725 vs 607). Partial Alpine matrix: `dual` default limits **94.1** vs SDK 88.9; anonymous limits **109.5** vs SDK 90.7; many-users limits **119.9**; OTP both 16.7.

**Winner: `limits_direct`, narrowly overall**, especially on low-rejection paths. SDK is competitive and wins the more rule-heavy `endpoint`/IP-rejection cases.

### 3. Best rejection throughput

Historical rejection-heavy runs: `ip` SDK **4076 total RPS** (3644 rejected) vs limits 3268 (2861) vs SlowAPI 964; `dual` SDK **6064** (5882) vs limits 4360 (4171) vs SlowAPI 1240; `user` limits **4113** (3903) slightly ahead of SDK 3643 (3455), SlowAPI 1420. Partial Alpine matrix agrees on ordering: `ip_tenant` SDK 621.8 total vs limits 584.2 vs SlowAPI 21.1; `user_tenant` SDK 683.8 vs SlowAPI 20.4; `api_key` limits 808.2 vs SlowAPI 21.9; OTP limits 377.9 / SDK 330.3 vs SlowAPI 10.4.

**Winner: `fastapi-redis-sdk`**, with `limits_direct` a close second and better in some per-user/API-key cases. SlowAPI is far behind.

### 4. Best worker scaling

Historical short worker sweep: baseline (no limiter) 933 → 1584 (2 workers) → 2252 RPS (4 workers), **2.41×** at 4 workers. With one shared IP quota, successful 2xx plateaus as workers increase; total RPS scales with rejection handling: SDK 786 → 1310 → 9151 total (1150 2xx at 4 workers); limits 774 → 1192 → 7228 total (1069 2xx); SlowAPI 678 → 1251 → 3378 total (1220 2xx). Partial Alpine baseline 50 VUs: 249.8 (w2) → 514.6 (w4), 2.06×; SDK total 581.8 → 927.6 (accepted 218.8 → 225.9), limits w2 226.6, SlowAPI w2 85.2.

**Winner: baseline scales best (expected); among limiters SDK has the highest total 4-worker throughput and limits is close.** Successful throughput is quota-bound, not worker-bound; Redis-backed counters stay shared across workers (tested).

### 5. Independent identity enforcement

All three enforce independent counters when given distinct scopes/keys: IP, signed user, signed tenant, account, API key, destination phone, and per-IP anonymous fallback (`anon:{ip}`). Identity is taken only from HMAC-signed bearer claims, never unsigned headers; trusted proxy handling uses the rightmost forwarded address. The 106-test suite covered tenant/account/API-key claims, shared tenant/API-key buckets, header spoofing, proxy trust, anonymous fallback, expiry, and multi-worker consistency (on the prior infra version). Partial identity profiles show independent buckets: e.g. Alpine `limits_direct` anonymous 109.5 2xx, many-users 119.9, NAT 98.8, rotating IP 69.6 2xx + 126.1 429; SDK 90.7 / 88.4+41.5 rej / 63.4+98.4 rej.

Caveats: multi-key rules are sequential, not one atomic transaction. A later rule rejecting does not roll back an earlier rule's increment; SDK's native path leaves over-limit counts unchanged, while limits/SlowAPI can increment past the limit. SDK requires route dependencies + explicit scopes for per-user rules (global middleware runs before auth and defaults to the route template). **All three enforce identities correctly when wired as in `app/candidates/`; no single winner, but SDK has the most built-in features and the most wiring pitfalls to remember.**

### 6. Safest Redis-failure behavior

Prior failure suite (26 rows): SDK and limits support explicit fail-open and fail-closed. On outage/timeout, fail-closed returns **429** without consuming backend capacity; fail-open accepts uncounted requests (observed 12 accepted during outage; recovery 256–357 ms). Pool exhaustion fail-open overshot the exact quota by **65** (365 accepted vs 300). OTP rules are fail-closed in all candidates: no provider call on Redis failure (SDK/limits 429; SlowAPI 500). SlowAPI is weakest: fail-closed errors surface as **500**, not 429; no built-in `Retry-After`/`X-RateLimit-*`; sync Redis calls block the loop.

**Winner: `limits_direct` with `RATE_FAIL_MODE=closed` (or SDK fail-closed)** — both return clean 429s and recover in ~0.3 s; use fail-closed where exact quotas matter, fail-open only where availability beats accounting. SlowAPI has the least safe failure semantics. Alpine rerun of failure suite is pending, so treat these absolute failure numbers as historical evidence.

### 7. Redis cost per request

On Redis 7.4.12 the SDK has no `INCREX` and uses its atomic Lua fallback (`EVALSHA` + internal `GET`/`INCRBY`/`EXPIRE`/`PTTL`), so partial-matrix observed cost is: SDK **~4.0 Redis ops per single-rule request** (`minimal`/`ip`) and **~8.0** (`dual`), **~12.0** (`otp`); `limits_direct` **~2.0** single rule, **4.0** dual, **6.4** otp; SlowAPI **~2.0** single rule, **4.1** dual, **8.3** otp. On Redis ≥ 8.8 (historical fast-track) SDK uses `INCREX` + `PTTL`: 2 commands per single rule, comparable to limits/SlowAPI. Server-side per-command times from the historical clean run: SDK increx ≈1–2.3 µs, pttl ≈0.2 µs; limits evalsha ≈7–12 µs + incrby ≈0.8–1.6 µs; SlowAPI evalsha ≈8–10 µs + expire/incrby. Partial-matrix µs values are inflated by 50-lane contention. **If Redis command count/cost matters, pin Redis ≥ 8.8 for the SDK or use `limits_direct`.**

### 8. Production candidate

**Pick `limits_direct`**: mature `limits` 5.8.0 engine, fully async redis-py, atomic fixed-window Lua per rule, smallest integration surface (~60 lines) and explicit control over identity keys, 429 body, and fail policy. Available data shows lowest overhead, best accepted/2xx throughput overall, near-best rejection throughput, low loop lag, and predictable failure behavior. Accept and document: sequential non-atomic multi-key checks, increments on rejected attempts, and add `Retry-After`/`X-RateLimit-*` in the glue if clients need them.

Choose **`fastapi-redis-sdk` 0.10.0** instead if you want batteries-included headers, middleware/global limiter, and fail-open/closed policy, and can accept a younger dependency and careful explicit scopes; it is best under heavy rejection load and fastest on Redis ≥ 8.8 native path.

Keep **`slowapi` 0.1.10** only for existing decorator-based code or preference for its syntax; it is slowest, blocks the event loop with sync Redis, returns 500 on fail-closed, and lags badly in rejection/OTP workloads. Pin `redis==7.4.1` and pair SlowAPI without its own `[redis]` extra.

## Confidence limits

The partial Alpine matrix is under-protocol (many groups <5 repeats), heavily oversubscribed (50 lanes on 10 cores), and missing the worker-4 baseline/limits/SlowAPI groups; the remaining 199 runs failed on Postgres connections, not on candidate behavior. Use the historical fast-track numbers for relative ranking and the partial matrix for direction; do not quote its absolute RPS as production capacity. Correctness/failure artifacts are from the preceding Redis 8.12.2 / Postgres 18.7 run and were not rerun after the Alpine image switch.
