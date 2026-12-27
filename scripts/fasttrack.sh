#!/usr/bin/env bash
# Fast-track runner: remaining core runs sequentially, then VU and worker sweeps
# in 3 parallel jobs isolated by Postgres database (bench_p1..3) and Redis DB (1..3).
set -u
cd "$(dirname "$0")/.."

run_bench() {
  local db="$1" rdb="$2"; shift 2
  BENCH_DATABASE_URL="postgresql+asyncpg://bench:bench@127.0.0.1:15432/${db}" \
  BENCH_PG_DSN="postgresql://bench:bench@127.0.0.1:15432/${db}" \
  BENCH_REDIS_URL="redis://127.0.0.1:6379/${rdb}" \
  uv run python scripts/run_benchmarks.py "$@"
}

run_bench bench 0 --tag core-fast \
  --candidates redis_sdk,slowapi,limits_direct \
  --modes minimal,ip,user,dual,endpoint,high \
  --vus 50 --workers 1 --repeats 1 --warmup 8 --measure 20 --cooldown 2 \
  --skip-existing > results/core-fast.log 2>&1

run_bench bench_p1 1 --tag vus-fast --candidates redis_sdk,slowapi,limits_direct --modes ip \
  --vus 1,10,20,100,250 --workers 1 --repeats 1 --warmup 2 --measure 5 --cooldown 1 > results/vus-ip.log 2>&1 &
run_bench bench_p2 2 --tag vus-fast --candidates redis_sdk,slowapi,limits_direct --modes user \
  --vus 1,10,20,100,250 --workers 1 --repeats 1 --warmup 2 --measure 5 --cooldown 1 > results/vus-user.log 2>&1 &
run_bench bench_p3 3 --tag vus-fast --candidates redis_sdk,slowapi,limits_direct --modes dual \
  --vus 1,10,20,100,250 --workers 1 --repeats 1 --warmup 2 --measure 5 --cooldown 1 > results/vus-dual.log 2>&1 &
wait

run_bench bench_p1 1 --tag workers-fast --candidates baseline,redis_sdk --modes ip \
  --vus 50 --workers 1,2,4 --repeats 1 --warmup 3 --measure 8 --cooldown 1 > results/workers-p1.log 2>&1 &
run_bench bench_p2 2 --tag workers-fast --candidates slowapi --modes ip \
  --vus 50 --workers 1,2,4 --repeats 1 --warmup 3 --measure 8 --cooldown 1 > results/workers-p2.log 2>&1 &
run_bench bench_p3 3 --tag workers-fast --candidates limits_direct --modes ip \
  --vus 50 --workers 1,2,4 --repeats 1 --warmup 3 --measure 8 --cooldown 1 > results/workers-p3.log 2>&1 &
wait
echo "fasttrack done"
