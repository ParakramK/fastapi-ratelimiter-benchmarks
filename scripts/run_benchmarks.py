"""Run k6 workload against one app instance per configuration and save raw JSON.

Example:
  uv run python scripts/run_benchmarks.py --tag full-shared \\
      --candidates redis_sdk,slowapi,limits_direct --modes ip,user,dual \\
      --vus 50 --workers 1 --repeats 3 --warmup 30 --measure 120 --cooldown 10
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.collect_metrics import (  # noqa: E402
    docker_stats,
    pg_prepare,
    pg_snapshot,
    redis_config,
    redis_prepare,
    redis_snapshot,
)

REDIS_URL = os.getenv("BENCH_REDIS_URL", "redis://127.0.0.1:6379/0")
DATABASE_URL = os.getenv(
    "BENCH_DATABASE_URL", "postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench"
)
AUTH_SECRET = "benchmark-secret-do-not-use-in-prod"
K6 = shutil.which("k6") or "k6"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def seed_db() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.seed"],
        cwd=ROOT,
        env=os.environ | {"DATABASE_URL": DATABASE_URL},
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"seed failed: {proc.stdout}\n{proc.stderr}")


class ProcessMonitor(threading.Thread):
    """Samples CPU% and RSS of the uvicorn process tree once a second."""

    def __init__(self, pid: int) -> None:
        super().__init__(daemon=True)
        self.pid = pid
        self.stop_event = threading.Event()
        self.samples: list[dict[str, float]] = []
        # cpu_percent(None) measures since the previous call on the same object
        self._cache: dict[int, psutil.Process] = {}

    def _procs(self) -> list[psutil.Process]:
        try:
            root = self._cache.setdefault(self.pid, psutil.Process(self.pid))
        except psutil.Error:
            return []
        pids = [self.pid]
        try:
            pids.extend(c.pid for c in root.children(recursive=True))
        except psutil.Error:
            pass
        out = []
        for pid in pids:
            proc = self._cache.get(pid)
            if proc is None:
                try:
                    proc = psutil.Process(pid)
                except psutil.Error:
                    continue
                self._cache[pid] = proc
            out.append(proc)
        return out

    def run(self) -> None:
        for p in self._procs():
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        t0 = time.monotonic()
        while not self.stop_event.wait(1.0):
            cpu = 0.0
            rss = 0
            n = 0
            for p in self._procs():
                try:
                    cpu += p.cpu_percent(None)
                    rss += p.memory_info().rss
                    n += 1
                except psutil.Error:
                    continue
            self.samples.append(
                {"t": round(time.monotonic() - t0, 2), "cpu_percent": round(cpu, 1), "rss_mb": round(rss / 1048576, 1), "procs": n}
            )

    def summary(self, window: tuple[float, float] | None = None) -> dict[str, Any]:
        if not self.samples:
            return {"samples": 0}
        cpus = [s["cpu_percent"] for s in self.samples]
        rss = [s["rss_mb"] for s in self.samples]
        out: dict[str, Any] = {
            "samples": len(self.samples),
            "procs": max(s["procs"] for s in self.samples),
            "cpu_percent_mean": round(sum(cpus) / len(cpus), 1),
            "cpu_percent_max": round(max(cpus), 1),
            "rss_mb_mean": round(sum(rss) / len(rss), 1),
            "rss_mb_max": round(max(rss), 1),
        }
        # Measure-window slice only (monitor t0 is ~k6 process launch; k6
        # scenario start lags by a fraction of a second).
        if window is not None:
            lo, hi = window
            mc = [s["cpu_percent"] for s in self.samples if lo <= s["t"] < hi]
            mr = [s["rss_mb"] for s in self.samples if lo <= s["t"] < hi]
            if mc:
                out.update(
                    {
                        "measure_samples": len(mc),
                        "cpu_percent_mean_measure": round(sum(mc) / len(mc), 1),
                        "cpu_percent_max_measure": round(max(mc), 1),
                        "rss_mb_mean_measure": round(sum(mr) / len(mr), 1),
                        "rss_mb_max_measure": round(max(mr), 1),
                    }
                )
        return out


def start_app(
    candidate: str,
    mode: str,
    workers: int,
    port: int,
    run_dir: Path,
    warmup: int,
    measure: int,
    cooldown: int,
    fail_mode: str = "open",
) -> tuple[subprocess.Popen[bytes], Any, Path]:
    metrics_dir = run_dir / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "CANDIDATE": candidate,
            "RATE_MODE": mode,
            "RATE_FAIL_MODE": fail_mode,
            "DATABASE_URL": DATABASE_URL,
            "REDIS_URL": REDIS_URL,
            "REDIS_MAX_CONNECTIONS": "300",
            "REDIS_SOCKET_TIMEOUT": "2.0",
            "REDIS_SOCKET_CONNECT_TIMEOUT": "2.0",
            "DB_POOL_SIZE": "10",
            "DB_MAX_OVERFLOW": "10",
            "DB_POOL_TIMEOUT": "30",
            "AUTH_SECRET": AUTH_SECRET,
            "METRICS_DIR": str(metrics_dir),
        }
    )
    log = open(run_dir / "uvicorn.log", "wb")
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--workers",
        str(workers),
        "--log-level",
        "warning",
        "--proxy-headers",
        "--forwarded-allow-ips",
        "127.0.0.1",
    ]
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30 + 10 * workers
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"app exited early, see {run_dir / 'uvicorn.log'}")
        try:
            r = httpx.get(f"{base}/products?page_size=1", timeout=2.0)
            if r.status_code == 200:
                return proc, log, metrics_dir
        except httpx.HTTPError:
            pass
        time.sleep(0.15)
    proc.kill()
    raise RuntimeError(f"app not ready, see {run_dir / 'uvicorn.log'}")


def stop_app(proc: subprocess.Popen[bytes], log: Any) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    try:
        log.close()
    except Exception:
        pass


def one_run(cfg: dict[str, Any], run_dir: Path) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    seed_db()
    redis_before = redis_prepare()
    pg_prepare()
    redis_cfg = redis_config()
    port = free_port()
    app_proc, log, metrics_dir = start_app(
        cfg["candidate"],
        cfg["mode"],
        cfg["workers"],
        port,
        run_dir,
        cfg["warmup"],
        cfg["measure"],
        cfg["cooldown"],
        cfg.get("fail_mode", "open"),
    )
    # drop the readiness probe hit and any connect noise before measuring
    try:
        redis = __import__("redis").Redis.from_url(REDIS_URL)
        redis.flushdb()
        redis.close()
    except Exception:
        pass
    monitor = ProcessMonitor(app_proc.pid)
    monitor.start()
    summary_path = run_dir / "summary.json"
    raw_metrics_path = run_dir / "k6_raw_metrics.json"
    k6_env = os.environ.copy()
    k6_env.update(
        {
            "VUS": str(cfg["vus"]),
            "WARMUP": str(cfg["warmup"]),
            "MEASURE": str(cfg["measure"]),
            "COOLDOWN": str(cfg["cooldown"]),
            "BASE_URL": f"http://127.0.0.1:{port}",
            "OUT": str(summary_path),
            "RAW_OUT": str(raw_metrics_path),
            "SCENARIO": cfg["scenario"],
            "IDENTITY": cfg.get("identity", "default"),
            "WORKLOAD": cfg.get("workload", "mix"),
        }
    )
    started = time.monotonic()
    k6 = subprocess.run(
        [K6, "run", "-q", "workload.js"],
        cwd=ROOT / "k6",
        env=k6_env,
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed = time.monotonic() - started
    monitor.stop_event.set()
    monitor.join(timeout=3)
    stop_app(app_proc, log)

    summary: dict[str, Any] | None = None
    if summary_path.exists():
        try:
            summary = json.loads(summary_path.read_text())
        except json.JSONDecodeError:
            summary = None
    workers_metrics = []
    for f in sorted(metrics_dir.glob("app-*.json")):
        try:
            workers_metrics.append(json.loads(f.read_text()))
        except Exception as exc:
            workers_metrics.append({"file": f.name, "error": str(exc)})
    provider_calls = sum(
        int(w.get("otp_provider_calls", 0))
        for w in workers_metrics
        if isinstance(w, dict)
    )

    try:
        rel_run_dir = str(run_dir.relative_to(ROOT))
    except ValueError:
        rel_run_dir = str(run_dir)

    result = {
        "config": cfg,
        "run_dir": rel_run_dir,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "k6_exit_code": k6.returncode,
        "k6_elapsed_s": round(elapsed, 2),
        "k6_stderr_tail": k6.stderr[-2000:],
        "summary": summary,
        "monitor": monitor.summary(
            window=(float(cfg["warmup"]), float(cfg["warmup"] + cfg["measure"]))
        ),
        "workers_metrics": workers_metrics,
        "otp_provider_calls_total": provider_calls,
        "redis_config": redis_cfg,
        "redis_before": redis_before,
        "redis_after": redis_snapshot(),
        "postgres": pg_snapshot(),
        "docker_stats": docker_stats(),
    }
    (run_dir / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    (run_dir / "k6_console.log").write_text(k6.stdout + "\n" + k6.stderr)
    return result


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--tag", required=True, help="subdirectory under out-root")
    p.add_argument("--out-root", default="results/raw", help="raw output root (relative to repo)")
    p.add_argument("--candidates", default="redis_sdk,slowapi,limits_direct")
    p.add_argument("--modes", default="minimal,ip,user,dual,endpoint,high")
    p.add_argument("--identity", default="default")
    p.add_argument("--workload", default="mix")
    p.add_argument("--fail-mode", default="open", choices=("open", "closed"))
    p.add_argument("--vus", default="1", help="comma-separated VU levels")
    p.add_argument("--workers", default="1", help="comma-separated worker counts")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--only-repeat", type=int, default=None,
                   help="run only this 1-based repeat index (for parallel repeat lanes)")
    p.add_argument("--warmup", type=int, default=30)
    p.add_argument("--measure", type=int, default=120)
    p.add_argument("--cooldown", type=int, default=10)
    p.add_argument("--skip-existing", action="store_true")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    out_root = Path(args.out_root)
    if not out_root.is_absolute():
        out_root = ROOT / out_root
    base = out_root / args.tag
    base.mkdir(parents=True, exist_ok=True)
    candidates = [c.strip() for c in args.candidates.split(",") if c.strip()]
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    vus_levels = [int(v) for v in args.vus.split(",") if v.strip()]
    worker_levels = [int(w) for w in args.workers.split(",") if w.strip()]
    mode_count = sum(
        1 if c == "baseline" else len(modes) for c in candidates
    )
    total = mode_count * len(vus_levels) * len(worker_levels) * args.repeats
    done = 0
    for candidate in candidates:
        cand_modes = ["off"] if candidate == "baseline" else modes
        for mode in cand_modes:
            for vus in vus_levels:
                for workers in worker_levels:
                    for rep in range(1, args.repeats + 1):
                        if args.only_repeat is not None and rep != args.only_repeat:
                            continue
                        suffix = ""
                        if args.identity != "default":
                            suffix += f"-{args.identity}"
                        if args.workload != "mix":
                            suffix += f"-{args.workload}"
                        name = f"{candidate}-{mode}-v{vus}-w{workers}{suffix}-r{rep}"
                        run_dir = base / name
                        done += 1
                        if args.skip_existing and (run_dir / "result.json").exists():
                            print(f"[{done}/{total}] {name} exists, skipped", flush=True)
                            continue
                        cfg = {
                            "tag": args.tag,
                            "candidate": candidate,
                            "scenario": scenario_for(candidate, mode),
                            "mode": mode,
                            "identity": args.identity,
                            "workload": args.workload,
                            "fail_mode": args.fail_mode,
                            "vus": vus,
                            "workers": workers,
                            "repeat": rep,
                            "warmup": args.warmup,
                            "measure": args.measure,
                            "cooldown": args.cooldown,
                        }
                        print(f"[{done}/{total}] {name} ...", flush=True)
                        t0 = time.monotonic()
                        try:
                            result = one_run(cfg, run_dir)
                            s = result.get("summary") or {}
                            print(
                                f"    ok={s.get('ok')} 429={s.get('limited_429')} "
                                f"err={s.get('error')} "
                                f"rps_ok={s.get('rps_ok', 0):.1f} "
                                f"rps_429={s.get('rps_429', 0):.1f} "
                                f"rps_total={s.get('rps_total', 0):.1f} "
                                f"p95_ok={s.get('lat_ok_ms', {}).get('p95', 0):.1f}ms "
                                f"p95_429={s.get('lat_429_ms', {}).get('p95', 0):.1f}ms "
                                f"iters={s.get('iterations')} "
                                f"wall={time.monotonic() - t0:.1f}s exit={result['k6_exit_code']}",
                                flush=True,
                            )
                        except Exception as exc:
                            print(f"    ERROR {type(exc).__name__}: {exc}", flush=True)
                            (run_dir / "error.txt").write_text(f"{type(exc).__name__}: {exc}\n")
                            raise


SCENARIO_BY_MODE = {
    "off": "A",
    "minimal": "B",
    "ip": "C",
    "user": "D",
    "dual": "E",
    "endpoint": "F",
    "high": "H",
}


def scenario_for(candidate: str, mode: str) -> str:
    # G (rejection performance) is derived from D runs' 2xx/429 split, and
    # E/F rejections are recorded the same way.
    if candidate == "baseline":
        return "A"
    return SCENARIO_BY_MODE.get(mode, mode)


if __name__ == "__main__":
    main()
