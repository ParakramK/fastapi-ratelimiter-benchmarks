"""Run the 5-repeat validation matrix in isolated parallel lanes.

Each lane gets its own Postgres database (bench_p1..bench_pN), its own Redis
server (redis:7-alpine with infra/redis.conf; lane 1 uses the compose
bench-redis), and its own app/k6 processes. Host CPU is shared across lanes
(documented). Individual repeats are assigned round-robin to lanes so lanes are
balanced. Raw output goes to validation-results/raw/<tag>/... (never results/raw/).

  uv run python scripts/run_validation_matrix.py [--lanes 50]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = "validation-results/raw"
LOGS = ROOT / "validation-results" / "logs"
REDIS_IMAGE = "redis:7-alpine"
CANDIDATES = ("baseline", "redis_sdk", "slowapi", "limits_direct")
KEY_CANDS = ("redis_sdk", "slowapi", "limits_direct")
CORE_MODES = ("minimal", "ip", "user", "dual", "ip_tenant", "user_tenant", "api_key", "otp")
IDENTITY_PROFILES = ("nat", "many_users", "rotating_ip", "anonymous")
VU_LEVELS = (1, 10, 20, 100, 250)
WORKERS = (2, 4)


@dataclass(frozen=True)
class Task:
    tag: str
    candidate: str
    mode: str
    identity: str
    workload: str
    vus: int
    workers: int

    def cmd(
        self,
        repeats: int,
        warmup: int,
        measure: int,
        cooldown: int,
        skip_existing: bool = False,
        only_repeat: int | None = None,
    ) -> list[str]:
        out = [
            sys.executable,
            "scripts/run_benchmarks.py",
            "--tag",
            self.tag,
            "--out-root",
            OUT_ROOT,
            "--candidates",
            self.candidate,
            "--modes",
            self.mode,
            "--identity",
            self.identity,
            "--workload",
            self.workload,
            "--vus",
            str(self.vus),
            "--workers",
            str(self.workers),
            "--repeats",
            str(repeats),
            "--warmup",
            str(warmup),
            "--measure",
            str(measure),
            "--cooldown",
            str(cooldown),
        ]
        if skip_existing:
            out.append("--skip-existing")
        if only_repeat is not None:
            out += ["--only-repeat", str(only_repeat)]
        return out


def build_tasks() -> list[Task]:
    tasks: list[Task] = []
    # Core comparison at VUs=50, 1 worker, 5 repeats each.
    tasks.append(Task("core", "baseline", "off", "default", "mix", 50, 1))
    for mode in CORE_MODES:
        for cand in KEY_CANDS:
            workload = "otp" if mode == "otp" else "mix"
            identity = "otp" if mode == "otp" else "default"
            tasks.append(Task("core", cand, mode, identity, workload, 50, 1))
    # Identity profiles under the dual IP+user policy (50 VUs, 1 worker).
    for profile in IDENTITY_PROFILES:
        for cand in KEY_CANDS:
            tasks.append(Task("identity", cand, "dual", profile, "mix", 50, 1))
    # Concurrency sweep (VUs=50 IP runs are in tag core).
    for vus in VU_LEVELS:
        for cand in KEY_CANDS:
            tasks.append(Task("vus", cand, "ip", "default", "mix", vus, 1))
    # Worker scaling (workers=1 IP runs are in tag core; baseline w1 is off).
    for workers in WORKERS:
        tasks.append(Task("workers", "baseline", "off", "default", "mix", 50, workers))
        for cand in KEY_CANDS:
            tasks.append(Task("workers", cand, "ip", "default", "mix", 50, workers))
    return tasks


def lane_containers(lanes: int) -> list[tuple[int, int, str]]:
    """(lane, redis port, redis container) for lane 1..lanes."""
    out = [(1, 6379, "bench-redis")]
    for i in range(2, lanes + 1):
        out.append((i, 16400 + i, f"bench-redis-l{i}"))
    return out


def ensure_infra(lanes: int) -> None:
    # Postgres lane databases bench_p1..bench_pN
    for i in range(1, lanes + 1):
        db = f"bench_p{i}"
        exists = subprocess.run(
            [
                "docker", "exec", "bench-postgres", "psql", "-U", "bench", "-d", "bench",
                "-Atc", f"select 1 from pg_database where datname='{db}'",
            ],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        if exists != "1":
            subprocess.run(
                [
                    "docker", "exec", "bench-postgres", "psql", "-U", "bench", "-d", "bench",
                    "-c", f'CREATE DATABASE "{db}"',
                ],
                capture_output=True, text=True, check=True,
            )
    # Extra Redis containers (identical image + config) for lanes >= 2.
    for lane, port, name in lane_containers(lanes):
        if lane == 1:
            continue
        found = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True, check=True
        ).stdout.split()
        if name in found:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, check=True)
        subprocess.run(
            [
                "docker", "run", "-d", "--name", name,
                "-p", f"127.0.0.1:{port}:6379",
                "-v", f"{ROOT / 'infra' / 'redis.conf'}:/usr/local/etc/redis/redis.conf:ro",
                REDIS_IMAGE, "redis-server", "/usr/local/etc/redis/redis.conf",
            ],
            capture_output=True, text=True, check=True,
        )


def cleanup_infra(lanes: int) -> None:
    for lane, _, name in lane_containers(lanes):
        if lane == 1:
            continue
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, check=False)


def lane_worker(lane: int, port: int, container: str, tasks: list[tuple[Task, int]], args: argparse.Namespace,
                progress: list[int], lock: threading.Lock) -> None:
    env = os.environ.copy()
    env.update(
        {
            "BENCH_DATABASE_URL": f"postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench_p{lane}",
            "BENCH_PG_DSN": f"postgresql://bench:bench@127.0.0.1:15432/bench_p{lane}",
            "BENCH_REDIS_URL": f"redis://127.0.0.1:{port}/0",
            "BENCH_REDIS_CONTAINER": container,
        }
    )
    log_path = LOGS / f"lane{lane}.log"
    time.sleep((lane - 1) * 0.2)
    for idx, (task, rep) in enumerate(tasks, 1):
        cmd = task.cmd(
            args.repeats, args.warmup, args.measure, args.cooldown,
            args.skip_existing, only_repeat=rep,
        )
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        header = f"[lane {lane} {stamp}] task {idx}/{len(tasks)}: {task} repeat={rep}\n"
        with lock:
            print(header, end="", flush=True)
        with open(log_path, "a") as log:
            log.write(header)
            log.flush()
            proc = subprocess.Popen(
                cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
            )
            rc = proc.wait()
            log.write(f"task exit={rc}\n")
            log.flush()
        if rc != 0:
            with open(log_path, "a") as log:
                log.write(f"ERROR lane {lane} task failed: {task}\n")
    with lock:
        print(f"[lane {lane}] done at {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--lanes", type=int, default=50)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--warmup", type=int, default=30)
    p.add_argument("--measure", type=int, default=120)
    p.add_argument("--cooldown", type=int, default=10)
    p.add_argument("--keep-containers", action="store_true")
    p.add_argument("--only-tag", default=None)
    p.add_argument("--skip-existing", action="store_true")
    args = p.parse_args()
    tasks = build_tasks()
    if args.only_tag:
        tasks = [t for t in tasks if t.tag == args.only_tag]
    lanes = args.lanes
    repeat_tasks = [(t, rep) for t in tasks for rep in range(1, args.repeats + 1)]
    buckets: list[list[tuple[Task, int]]] = [[] for _ in range(lanes)]
    for i, t in enumerate(repeat_tasks):
        buckets[i % lanes].append(t)
    LOGS.mkdir(parents=True, exist_ok=True)
    (ROOT / "validation-results" / "raw").mkdir(parents=True, exist_ok=True)
    ensure_infra(lanes)
    print(f"{len(tasks)} groups, {len(repeat_tasks)} repeats, {lanes} lanes, "
          f"protocol={args.warmup}/{args.measure}/{args.cooldown}s", flush=True)
    for i, b in enumerate(buckets, 1):
        print(f" lane {i}: {len(b)} groups", flush=True)
    progress = [0] * lanes
    lock = threading.Lock()
    threads = []
    try:
        for (lane, port, container), bucket in zip(lane_containers(lanes), buckets):
            th = threading.Thread(
                target=lane_worker,
                args=(lane, port, container, bucket, args, progress, lock),
                daemon=False,
            )
            th.start()
            threads.append(th)
        for th in threads:
            th.join()
        print("all lanes done", flush=True)
    finally:
        if not args.keep_containers:
            cleanup_infra(lanes)


if __name__ == "__main__":
    main()
