"""Aggregate validation-results raw runs into machine-readable data and tables.

Reads validation-results/raw/*/*/result.json and (when present) failure and
correctness outputs, then writes:
  validation-results/machine-readable/{environment,runs,aggregates,repeatability,
                                       resources,otp,correctness}.json
  validation-results/{tables,repeatability,failures,correctness}.md
"""

from __future__ import annotations

import json
import platform
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VALID = ROOT / "validation-results"
RAW = VALID / "raw"
MACH = VALID / "machine-readable"

CAND_ORDER = ["baseline", "redis_sdk", "slowapi", "limits_direct"]
MODE_ORDER = [
    "off",
    "minimal",
    "ip",
    "user",
    "dual",
    "ip_tenant",
    "user_tenant",
    "api_key",
    "otp",
    "endpoint",
    "high",
]
TAG_ORDER = ["core", "identity", "vus", "workers"]


def num(x: Any, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def stats(xs: list[float]) -> dict[str, float | int]:
    xs = [float(x) for x in xs]
    n = len(xs)
    if not n:
        return {"n": 0, "mean": 0.0, "median": 0.0, "stdev": 0.0, "min": 0.0, "max": 0.0, "cv_pct": 0.0}
    mean = sum(xs) / n
    sd = statistics.stdev(xs) if n > 1 else 0.0
    return {
        "n": n,
        "mean": round(mean, 4),
        "median": round(statistics.median(xs), 4),
        "stdev": round(sd, 4),
        "min": round(min(xs), 4),
        "max": round(max(xs), 4),
        "cv_pct": round(sd / mean * 100.0, 2) if mean else 0.0,
    }


def load_results() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in sorted(RAW.glob("*/*/result.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        if d.get("summary"):
            d["_path"] = str(p)
            out.append(d)
    return out


def flatten(r: dict[str, Any]) -> dict[str, Any]:
    c = r["config"]
    s = r["summary"]
    w = r.get("workers_metrics", [])
    mon = r.get("monitor", {})
    workers = c.get("workers", 1)
    iter_all = int(s.get("iterations") or 0)
    run_total = int(s.get("run_total") or 0)

    lag_p99 = [num(x.get("loop_lag_ms", {}).get("p99")) for x in w if isinstance(x, dict) and "loop_lag_ms" in x]
    lag_max = [num(x.get("loop_lag_ms", {}).get("max")) for x in w if isinstance(x, dict) and "loop_lag_ms" in x]
    db_checked = [int(x.get("db_pool", {}).get("max_checkedout", 0)) for x in w if isinstance(x, dict)]
    db_overflow = [int(x.get("db_pool", {}).get("max_overflow", 0)) for x in w if isinstance(x, dict)]
    db_size = [int(x.get("db_pool", {}).get("pool_size", 0)) for x in w if isinstance(x, dict)]
    rmax = [int(x.get("redis_pool", {}).get("max_connections", 0)) for x in w if isinstance(x, dict)]
    rinuse = [int(x.get("redis_pool", {}).get("max_in_use", 0)) for x in w if isinstance(x, dict)]
    rpeak = [int(x.get("redis_pool", {}).get("peak_connections", 0)) for x in w if isinstance(x, dict)]
    rutil = [num(x.get("redis_pool", {}).get("utilization")) for x in w if isinstance(x, dict)]
    rpeakutil = [num(x.get("redis_pool", {}).get("peak_utilization")) for x in w if isinstance(x, dict)]

    cmds: dict[str, dict[str, float]] = {}
    total_calls = 0.0
    weighted_usec = 0.0
    for name, st in r.get("redis_after", {}).get("commands", {}).items():
        calls = int(st.get("calls", 0))
        upc = num(st.get("usec_per_call"))
        cmds[name] = {"calls": calls, "usec_per_call": round(upc, 3)}
        total_calls += calls
        weighted_usec += calls * upc
    redis_usec_weighted = weighted_usec / total_calls if total_calls else 0.0
    ops_per_req = total_calls / iter_all if iter_all else 0.0

    pg = r.get("postgres", {})
    rs = r.get("redis_after", {})
    docker = r.get("docker_stats", [])
    dmap = {
        x.get("name"): x for x in docker if isinstance(x, dict) and x.get("name")
    }

    out = {
        "tag": c.get("tag"),
        "candidate": c.get("candidate"),
        "mode": c.get("mode"),
        "identity": c.get("identity", "default"),
        "workload": c.get("workload", "mix"),
        "vus": c.get("vus"),
        "workers": workers,
        "repeat": c.get("repeat"),
        "fail_mode": c.get("fail_mode", "open"),
        "protocol": {
            "warmup_s": c.get("warmup"),
            "measure_s": c.get("measure"),
            "cooldown_s": c.get("cooldown"),
        },
        "timestamp_utc": r.get("timestamp_utc"),
        "run_dir": r.get("run_dir"),
        "k6_exit_code": r.get("k6_exit_code"),
        "k6_elapsed_s": r.get("k6_elapsed_s"),
        "measured_requests": s.get("measured_requests"),
        "ok": s.get("ok"),
        "limited_429": s.get("limited_429"),
        "other": s.get("other"),
        "other_4xx": s.get("other_4xx"),
        "other_5xx": s.get("other_5xx"),
        "timeouts": s.get("timeouts"),
        "error": s.get("error"),
        "rps_ok": num(s.get("rps_ok")),
        "rps_429": num(s.get("rps_429")),
        "rps_error": num(s.get("rps_error")),
        "rps_total": num(s.get("rps_total")),
        "rps_4xx_other": num(s.get("rps_4xx_other")),
        "rps_5xx": num(s.get("rps_5xx")),
        "lat_ok_ms": s.get("lat_ok_ms", {}),
        "lat_429_ms": s.get("lat_429_ms", {}),
        "lat_error_ms": s.get("lat_error_ms", {}),
        "lat_other_ms": s.get("lat_other_ms", {}),
        "lat_4xx_ms": s.get("lat_4xx_ms", {}),
        "iterations": iter_all,
        "run_total": run_total,
        "run_ok": s.get("run_ok"),
        "run_429": s.get("run_429"),
        "run_other": s.get("run_other"),
        "cpu_percent_mean": num(mon.get("cpu_percent_mean")),
        "cpu_percent_mean_measure": num(mon.get("cpu_percent_mean_measure")),
        "rss_mb_max": num(mon.get("rss_mb_max")),
        "rss_mb_max_measure": num(mon.get("rss_mb_max_measure")),
        "loop_lag_p99_max": max(lag_p99) if lag_p99 else 0.0,
        "loop_lag_max": max(lag_max) if lag_max else 0.0,
        "db_pool_max_checkedout_sum": sum(db_checked),
        "db_pool_max_checkedout_max": max(db_checked) if db_checked else 0,
        "db_pool_max_overflow_sum": sum(db_overflow),
        "db_pool_size_sum": sum(db_size),
        "db_pool_potential_connections": max(db_size) * 2 if db_size else 0,
        "redis_pool_max_connections_per_worker": max(rmax) if rmax else 0,
        "redis_pool_max_connections_total": sum(rmax),
        "redis_pool_max_in_use_sum": sum(rinuse),
        "redis_pool_peak_connections_sum": sum(rpeak),
        "redis_pool_utilization_max": max(rutil) if rutil else 0.0,
        "redis_pool_peak_utilization_max": max(rpeakutil) if rpeakutil else 0.0,
        "redis_commands": cmds,
        "redis_total_calls": int(total_calls),
        "redis_ops_per_request": round(ops_per_req, 4),
        "redis_usec_per_call_weighted": round(redis_usec_weighted, 3),
        "pg_total_calls": int(pg.get("pg_total_calls", 0)),
        "pg_total_exec_ms": num(pg.get("pg_total_exec_ms")),
        "pg_mean_exec_ms": num(pg.get("pg_mean_exec_ms")),
        "pg_connections": int(pg.get("connections", 0)),
        "pg_statements": pg.get("statements", []),
        "orders_added": max(0, int(pg.get("orders_count", 20000)) - 20000),
        "db_size_mb": round(num(pg.get("db_size_bytes")) / 1048576.0, 2),
        "redis_used_mb": round(num(rs.get("used_memory_bytes")) / 1048576.0, 2),
        "redis_peak_mb": round(num(rs.get("used_memory_peak_bytes")) / 1048576.0, 2),
        "redis_version": (r.get("redis_config") or {}).get("redis_version"),
        "redis_connected_clients": rs.get("connected_clients"),
        "redis_rejected_connections": rs.get("rejected_connections", 0),
        "redis_evicted_keys": rs.get("evicted_keys", 0),
        "docker": dmap,
    }
    calls_total = int(r.get("otp_provider_calls_total", 0))
    out["otp_provider_calls_full_run"] = calls_total
    out["otp_provider_calls_in_measure"] = int(s.get("ok") or 0) if c.get("workload") == "otp" or c.get("mode") == "otp" else 0
    out["otp_prevented_in_measure"] = (
        int(s.get("measured_requests") or 0) - int(s.get("ok") or 0)
        if (c.get("workload") == "otp" or c.get("mode") == "otp")
        else 0
    )
    out["otp_provider_matches_full_run_ok"] = (
        calls_total == int(s.get("run_ok") or 0)
        if (c.get("workload") == "otp" or c.get("mode") == "otp")
        else None
    )
    return out


def group_key(r: dict[str, Any]) -> tuple[Any, ...]:
    return (
        r["tag"],
        r["candidate"],
        r["mode"],
        r["identity"],
        r["workload"],
        r["vus"],
        r["workers"],
    )


def sort_key(k: tuple[Any, ...]) -> tuple[Any, ...]:
    tag, cand, mode, identity, workload, vus, workers = k
    return (
        TAG_ORDER.index(tag) if tag in TAG_ORDER else 99,
        str(tag),
        MODE_ORDER.index(mode) if mode in MODE_ORDER else 99,
        CAND_ORDER.index(cand) if cand in CAND_ORDER else 99,
        str(identity),
        str(workload),
        vus or 0,
        workers or 0,
    )


def key_dict(k: tuple[Any, ...]) -> dict[str, Any]:
    tag, cand, mode, identity, workload, vus, workers = k
    return {
        "tag": tag,
        "candidate": cand,
        "mode": mode,
        "identity": identity,
        "workload": workload,
        "vus": vus,
        "workers": workers,
    }


def summarize_group(runs: list[dict[str, Any]]) -> dict[str, Any]:
    def vals(fn):
        return [fn(r) for r in runs]

    def lat(r, name, q):
        return num(r.get(name, {}).get(q))

    rps_ok = vals(lambda r: r["rps_ok"])
    rps_429 = vals(lambda r: r["rps_429"])
    rps_err = vals(lambda r: r["rps_error"])
    rps_tot = vals(lambda r: r["rps_total"])
    ok = sum(int(r["ok"]) for r in runs)
    lim = sum(int(r["limited_429"]) for r in runs)
    n = len(runs)
    g: dict[str, Any] = {
        "n": n,
        "rps_ok": stats(rps_ok),
        "rps_429": stats(rps_429),
        "rps_error": stats(rps_err),
        "rps_total": stats(rps_tot),
        "rps_4xx_other": stats(vals(lambda r: r["rps_4xx_other"])),
        "rps_5xx": stats(vals(lambda r: r["rps_5xx"])),
        "counts": {
            "ok": ok,
            "limited_429": lim,
            "other": sum(int(r["other"]) for r in runs),
            "other_4xx": sum(int(r["other_4xx"]) for r in runs),
            "other_5xx": sum(int(r["other_5xx"]) for r in runs),
            "timeouts": sum(int(r["timeouts"]) for r in runs),
            "error": sum(int(r["error"]) for r in runs),
            "measured_requests": sum(int(r["measured_requests"]) for r in runs),
            "ok_share": round(ok / (ok + lim), 4) if (ok + lim) else 0.0,
        },
        "latency_ms": {},
    }
    for name in ("lat_ok_ms", "lat_429_ms", "lat_error_ms", "lat_other_ms"):
        for q in ("med", "p90", "p95", "p99", "max"):
            g["latency_ms"][f"{name}.{q}"] = stats(vals(lambda r, name=name, q=q: lat(r, name, q)))
    for field in (
        "cpu_percent_mean",
        "cpu_percent_mean_measure",
        "rss_mb_max",
        "rss_mb_max_measure",
        "loop_lag_p99_max",
        "loop_lag_max",
        "db_pool_max_checkedout_sum",
        "db_pool_max_checkedout_max",
        "db_pool_max_overflow_sum",
        "db_pool_size_sum",
        "db_pool_potential_connections",
        "redis_pool_max_connections_per_worker",
        "redis_pool_max_connections_total",
        "redis_pool_max_in_use_sum",
        "redis_pool_peak_connections_sum",
        "redis_pool_utilization_max",
        "redis_pool_peak_utilization_max",
        "redis_connected_clients",
        "redis_rejected_connections",
        "redis_evicted_keys",
        "redis_ops_per_request",
        "redis_usec_per_call_weighted",
        "redis_total_calls",
        "pg_total_calls",
        "pg_total_exec_ms",
        "pg_mean_exec_ms",
        "pg_connections",
        "orders_added",
        "db_size_mb",
        "redis_used_mb",
        "redis_peak_mb",
    ):
        g[field] = stats(vals(lambda r, field=field: num(r[field])))

    # Per-command Redis stats aggregated across repeats.
    cmd_calls: dict[str, list[float]] = defaultdict(list)
    cmd_usec: dict[str, list[float]] = defaultdict(list)
    for r in runs:
        for name, st in r["redis_commands"].items():
            cmd_calls[name].append(num(st["calls"]))
            cmd_usec[name].append(num(st["usec_per_call"]))
    g["redis_commands"] = {
        name: {
            "calls": stats(cmd_calls[name]),
            "usec_per_call": stats(cmd_usec[name]),
        }
        for name in sorted(cmd_calls)
    }

    is_otp = any(r["workload"] == "otp" or r["mode"] == "otp" for r in runs)
    if is_otp:
        g["otp"] = {
            "provider_calls_full_run": stats(vals(lambda r: r["otp_provider_calls_full_run"])),
            "provider_calls_in_measure": stats(vals(lambda r: r["otp_provider_calls_in_measure"])),
            "prevented_in_measure": stats(vals(lambda r: r["otp_prevented_in_measure"])),
            "provider_calls_match_run_ok_all": all(
                bool(r["otp_provider_matches_full_run_ok"]) for r in runs
            ),
        }
    return g


def opt_num(v: float, digits: int = 1) -> str:
    return f"{v:.{digits}f}"


def fmt_stats(s: dict[str, Any], digits: int = 1, spread: bool = True) -> str:
    if spread:
        return f"{s['mean']:.{digits}f} ± {s['stdev']:.{digits}f}"
    return f"{s['mean']:.{digits}f}"


def table_lines(groups: list[dict[str, Any]], *, tag: str | None = None) -> list[str]:
    keys = [
        "mode",
        "identity",
        "workload",
        "vus",
        "workers",
    ]
    varying = []
    if tag is not None:
        sub = [g for g in groups if g["tag"] == tag]
    else:
        sub = groups
    if not sub:
        return []
    for k in keys:
        if len({str(g[k]) for g in sub}) > 1:
            varying.append(k)
    # always show candidate; omit identity/workload when a single value
    cols = ["candidate"] + varying
    head = (
        "| "
        + " | ".join(cols)
        + " | n | RPS 2xx (mean±sd) | RPS 429 (mean±sd) | RPS err | RPS total | 2xx share |"
        " p50 2xx | p90 2xx | p95 2xx | p99 2xx | max 2xx | p95 429 | p95 err | app CPU% | loop p99 ms |"
        " DB pool max | Redis pool inuse/peak | Redis ops/req | Redis us/call | PG mean ms |"
    )
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for g in sorted(sub, key=lambda x: sort_key(group_key(x))):
        lat = g["latency_ms"]
        rp = g["redis_pool_peak_connections_sum"]["mean"]
        ri = g["redis_pool_max_in_use_sum"]["mean"]
        row = [str(g[c]) for c in cols]
        row += [
            str(g["n"]),
            fmt_stats(g["rps_ok"]),
            fmt_stats(g["rps_429"]),
            opt_num(g["rps_error"]["mean"], 1),
            opt_num(g["rps_total"]["mean"], 1),
            f"{g['counts']['ok_share'] * 100:.1f}%",
            opt_num(lat["lat_ok_ms.med"]["mean"], 1),
            opt_num(lat["lat_ok_ms.p90"]["mean"], 1),
            opt_num(lat["lat_ok_ms.p95"]["mean"], 1),
            opt_num(lat["lat_ok_ms.p99"]["mean"], 1),
            opt_num(lat["lat_ok_ms.max"]["mean"], 1),
            opt_num(lat["lat_429_ms.p95"]["mean"], 1),
            opt_num(lat["lat_error_ms.p95"]["mean"], 1),
            opt_num(g["cpu_percent_mean_measure"]["mean"], 0),
            opt_num(g["loop_lag_p99_max"]["mean"], 1),
            opt_num(g["db_pool_max_checkedout_sum"]["mean"], 1),
            f"{ri:.1f}/{rp:.1f}",
            opt_num(g["redis_ops_per_request"]["mean"], 2),
            opt_num(g["redis_usec_per_call_weighted"]["mean"], 2),
            opt_num(g["pg_mean_exec_ms"]["mean"], 2),
        ]
        lines.append("| " + " | ".join(row) + " |")
    return lines


def redis_cmd_text(g: dict[str, Any]) -> str:
    parts = [
        f"{name} {st['usec_per_call']['mean']:.2f}us ({st['calls']['mean']:.0f})"
        for name, st in g["redis_commands"].items()
    ]
    return ", ".join(parts) if parts else "–"


def env_info() -> dict[str, Any]:
    def run(*args: str) -> str:
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return ""

    try:
        import importlib.metadata as md

        versions = {
            name: md.version(name)
            for name in (
                "fastapi",
                "uvicorn",
                "sqlalchemy",
                "asyncpg",
                "pydantic",
                "redis",
                "fastapi-redis-sdk",
                "slowapi",
                "limits",
            )
        }
    except Exception:
        versions = {}
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": __import__("os").cpu_count(),
        "python": platform.python_version(),
        "k6": run("k6", "version"),
        "docker": run("docker", "version", "--format", "{{.Server.Version}}"),
        "hostname": platform.node(),
        "versions": versions,
    }


def parse_junit(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        tree = ET.parse(path)
    except Exception:
        return None
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    cases = []
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "time": 0.0}
    for suite in suites:
        totals["tests"] += int(suite.attrib.get("tests", 0))
        totals["failures"] += int(suite.attrib.get("failures", 0))
        totals["errors"] += int(suite.attrib.get("errors", 0))
        totals["skipped"] += int(suite.attrib.get("skipped", 0))
        totals["time"] += float(suite.attrib.get("time", 0.0))
        for tc in suite.findall("testcase"):
            failure = tc.find("failure")
            error = tc.find("error")
            skipped = tc.find("skipped")
            status = "passed"
            message = ""
            if failure is not None:
                status = "failed"
                message = (failure.attrib.get("message") or failure.text or "")[:500]
            elif error is not None:
                status = "error"
                message = (error.attrib.get("message") or error.text or "")[:500]
            elif skipped is not None:
                status = "skipped"
            cases.append(
                {
                    "classname": tc.attrib.get("classname", ""),
                    "name": tc.attrib.get("name", ""),
                    "time": float(tc.attrib.get("time", 0.0)),
                    "status": status,
                    "message": message,
                }
            )
    totals["time"] = round(totals["time"], 2)
    return {"totals": totals, "cases": cases}


def main() -> None:
    MACH.mkdir(parents=True, exist_ok=True)
    raw_runs = load_results()
    runs = [flatten(r) for r in raw_runs]
    runs.sort(key=lambda r: (sort_key(group_key(r)), r.get("repeat") or 0))
    (MACH / "runs.json").write_text(json.dumps(runs, indent=1) + "\n")

    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        grouped[group_key(r)].append(r)
    groups: list[dict[str, Any]] = []
    for k, rs in sorted(grouped.items(), key=lambda kv: sort_key(kv[0])):
        g = key_dict(k)
        g["protocol"] = rs[0]["protocol"]
        g.update(summarize_group(rs))
        groups.append(g)
    (MACH / "aggregates.json").write_text(
        json.dumps(
            {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "group_count": len(groups),
                "run_count": len(runs),
                "groups": groups,
            },
            indent=1,
        )
        + "\n"
    )

    resources = [
        {
            **{k: g[k] for k in ("tag", "candidate", "mode", "identity", "vus", "workers", "n")},
            "cpu_percent_mean_measure": g["cpu_percent_mean_measure"],
            "cpu_percent_mean": g["cpu_percent_mean"],
            "rss_mb_max": g["rss_mb_max"],
            "loop_lag_p99_max": g["loop_lag_p99_max"],
            "db_pool_size_sum": g["db_pool_size_sum"],
            "db_pool_max_checkedout_sum": g["db_pool_max_checkedout_sum"],
            "db_pool_max_checkedout_max": g["db_pool_max_checkedout_max"],
            "db_pool_max_overflow_sum": g["db_pool_max_overflow_sum"],
            "db_pool_potential_connections": g["db_pool_potential_connections"],
            "redis_pool_max_connections_per_worker": g[
                "redis_pool_max_connections_per_worker"
            ],
            "redis_pool_max_connections_total": g["redis_pool_max_connections_total"],
            "redis_pool_max_in_use_sum": g["redis_pool_max_in_use_sum"],
            "redis_pool_peak_connections_sum": g["redis_pool_peak_connections_sum"],
            "redis_pool_utilization_max": g["redis_pool_utilization_max"],
            "redis_pool_peak_utilization_max": g["redis_pool_peak_utilization_max"],
            "redis_connected_clients": g["redis_connected_clients"],
            "redis_rejected_connections": g["redis_rejected_connections"],
            "redis_evicted_keys": g["redis_evicted_keys"],
            "redis_ops_per_request": g["redis_ops_per_request"],
            "redis_usec_per_call_weighted": g["redis_usec_per_call_weighted"],
            "pg_mean_exec_ms": g["pg_mean_exec_ms"],
            "pg_connections": g["pg_connections"],
            "redis_used_mb": g["redis_used_mb"],
            "redis_peak_mb": g["redis_peak_mb"],
            "db_size_mb": g["db_size_mb"],
            "orders_added": g["orders_added"],
        }
        for g in groups
    ]
    (MACH / "resources.json").write_text(json.dumps(resources, indent=1) + "\n")

    otp = [
        {**{k: g[k] for k in ("tag", "candidate", "mode", "identity", "workload", "vus", "workers", "n")}, **g["otp"]}
        for g in groups
        if "otp" in g
    ]
    (MACH / "otp.json").write_text(json.dumps(otp, indent=1) + "\n")

    # Repeatability: stdev/CV across repeats of every metric that matters.
    rep_groups = []
    for g in groups:
        if g["n"] < 2:
            continue
        rr = {**{k: g[k] for k in ("tag", "candidate", "mode", "identity", "workload", "vus", "workers", "n")}}
        rr["metrics"] = {
            "rps_ok": g["rps_ok"],
            "rps_429": g["rps_429"],
            "rps_error": g["rps_error"],
            "rps_total": g["rps_total"],
            "p95_ok_ms": g["latency_ms"]["lat_ok_ms.p95"],
            "p95_429_ms": g["latency_ms"]["lat_429_ms.p95"],
            "p50_ok_ms": g["latency_ms"]["lat_ok_ms.med"],
            "cpu_percent_mean_measure": g["cpu_percent_mean_measure"],
            "loop_lag_p99_max": g["loop_lag_p99_max"],
        }
        rep_groups.append(rr)
    ok_cvs = [x["metrics"]["rps_ok"]["cv_pct"] for x in rep_groups]
    total_cvs = [x["metrics"]["rps_total"]["cv_pct"] for x in rep_groups]
    p95_cvs = [x["metrics"]["p95_ok_ms"]["cv_pct"] for x in rep_groups]
    rep_summary = {
        "repeated_groups": len(rep_groups),
        "rps_ok_cv_pct": stats(ok_cvs),
        "rps_total_cv_pct": stats(total_cvs),
        "p95_ok_ms_cv_pct": stats(p95_cvs),
        "groups_rps_ok_cv_le_5pct": sum(1 for v in ok_cvs if v <= 5),
        "groups_rps_ok_cv_le_10pct": sum(1 for v in ok_cvs if v <= 10),
        "groups_rps_ok_cv_gt_15pct": sum(1 for v in ok_cvs if v > 15),
    }
    (MACH / "repeatability.json").write_text(
        json.dumps(
            {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "definition": "sample stdev across repeats; CV = stdev/mean*100",
                "summary": rep_summary,
                "groups": rep_groups,
            },
            indent=1,
        )
        + "\n"
    )

    env = env_info()
    env["app_config"] = {
        "db_pool_size_per_worker": 10,
        "db_max_overflow_per_worker": 10,
        "db_pool_timeout_s": 30,
        "db_potential_connections_per_worker": 20,
        "redis_max_connections_per_worker": 300,
        "redis_socket_timeout_s": 2.0,
        "redis_socket_connect_timeout_s": 2.0,
        "uvicorn_proxy_headers": True,
        "forwarded_allow_ips": "127.0.0.1",
    }
    (MACH / "environment.json").write_text(json.dumps(env, indent=1) + "\n")

    correctness = parse_junit(MACH / "correctness.xml")
    if correctness:
        (MACH / "correctness.json").write_text(json.dumps(correctness, indent=1) + "\n")

    # ---------------- tables.md ----------------
    lines = [
        "# Validation aggregated tables",
        "",
        f"Generated {datetime.now(timezone.utc).isoformat()} from {len(runs)} raw runs "
        f"({len(groups)} configuration groups) under `validation-results/raw/`.",
        "",
        "RPS cells are mean ± sample stdev across repeats. `p95 2xx` etc. are latency in ms "
        "within the k6 measurement window. `Redis ops/req` is the sum of reported Redis "
        "command calls divided by all k6 iterations (warm-up + measure + cooldown; quota "
        "rejections can stop before later rules, so this is observed cost per request). "
        "`Redis pool inuse/peak` is the sum across workers of peak in-use and created "
        "connections sampled out-of-band. SlowAPI executes sync Redis calls inside the "
        "event loop, so its in-use sample is usually 0 while peak created connections is 1.",
        "",
        "## Protocol",
        "",
    ]
    protocols = sorted(
        {
            (r["protocol"]["warmup_s"], r["protocol"]["measure_s"], r["protocol"]["cooldown_s"])
            for r in runs
        }
    )
    lines += ["| warm-up s | measure s | cooldown s |", "|---|---|---|"]
    for w, m, c in protocols:
        lines.append(f"| {w} | {m} | {c} |")
    lines += ["", "## All configuration groups", ""]
    lines += table_lines(groups)
    for tag in [t for t in TAG_ORDER if any(g["tag"] == t for g in groups)] + sorted(
        {g["tag"] for g in groups if g["tag"] not in TAG_ORDER}
    ):
        lines += ["", f"## Tag `{tag}`", ""]
        lines += table_lines(groups, tag=tag)

    lines += ["", "## Distribution summary: mean / median / stdev across repeats", ""]
    lines += [
        "| candidate | mode | identity | VUs | workers | n | RPS 2xx (mean / median / sd) | RPS 429 (mean / median / sd) | RPS err (mean / median / sd) | RPS total (mean / median / sd) | p95 2xx ms (mean / median / sd) | p95 429 ms (mean / median / sd) | p95 err ms (mean / median / sd) | CPU% (mean / median / sd) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    def triplet(s: dict[str, Any], digits: int = 1) -> str:
        return f"{s['mean']:.{digits}f} / {s['median']:.{digits}f} / {s['stdev']:.{digits}f}"

    for g in groups:
        lat = g["latency_ms"]
        lines.append(
            f"| {g['candidate']} | {g['mode']} | {g['identity']} | {g['vus']} | {g['workers']} | {g['n']} | "
            f"{triplet(g['rps_ok'])} | {triplet(g['rps_429'])} | {triplet(g['rps_error'])} | {triplet(g['rps_total'])} | "
            f"{triplet(lat['lat_ok_ms.p95'])} | {triplet(lat['lat_429_ms.p95'])} | {triplet(lat['lat_error_ms.p95'])} | "
            f"{triplet(g['cpu_percent_mean_measure'])} |"
        )

    lines += ["", "## Latency percentiles by group (mean across repeats, ms)", ""]
    lines += [
        "| candidate | mode | identity | VUs | workers | 2xx p50 | 2xx p90 | 2xx p95 | 2xx p99 | 2xx max | 429 p50 | 429 p90 | 429 p95 | 429 p99 | 429 max | err p50 | err p90 | err p95 | err p99 | err max |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in groups:
        lat = g["latency_ms"]
        lines.append(
            f"| {g['candidate']} | {g['mode']} | {g['identity']} | {g['vus']} | {g['workers']} | "
            f"{lat['lat_ok_ms.med']['mean']:.1f} | {lat['lat_ok_ms.p90']['mean']:.1f} | "
            f"{lat['lat_ok_ms.p95']['mean']:.1f} | {lat['lat_ok_ms.p99']['mean']:.1f} | {lat['lat_ok_ms.max']['mean']:.1f} | "
            f"{lat['lat_429_ms.med']['mean']:.1f} | {lat['lat_429_ms.p90']['mean']:.1f} | "
            f"{lat['lat_429_ms.p95']['mean']:.1f} | {lat['lat_429_ms.p99']['mean']:.1f} | {lat['lat_429_ms.max']['mean']:.1f} | "
            f"{lat['lat_error_ms.med']['mean']:.1f} | {lat['lat_error_ms.p90']['mean']:.1f} | "
            f"{lat['lat_error_ms.p95']['mean']:.1f} | {lat['lat_error_ms.p99']['mean']:.1f} | {lat['lat_error_ms.max']['mean']:.1f} |"
        )

    lines += ["", "## Redis command cost (mean over repeats; calls in parentheses)", ""]
    lines += [
        "| candidate | mode | identity | VUs | workers | Redis ops/req | Redis us/call (weighted) | per-command usec/call (mean calls) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for g in groups:
        lines.append(
            f"| {g['candidate']} | {g['mode']} | {g['identity']} | {g['vus']} | {g['workers']} | "
            f"{g['redis_ops_per_request']['mean']:.2f} | {g['redis_usec_per_call_weighted']['mean']:.2f} | {redis_cmd_text(g)} |"
        )

    lines += ["", "## Resource utilization comparison", ""]
    lines += [
        "| candidate | mode | identity | VUs | workers | app CPU% (measure) | RSS max MB | loop lag p99 ms | DB pool size sum | DB pool checkedout max/worker sum | DB overflow max sum | DB potential conn (10+10/worker) | Redis max conn sum | Redis in-use sum | Redis peak conn sum | PG mean ms | Redis peak MiB | DB size MiB |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in groups:
        lines.append(
            f"| {g['candidate']} | {g['mode']} | {g['identity']} | {g['vus']} | {g['workers']} | "
            f"{g['cpu_percent_mean_measure']['mean']:.1f} | {g['rss_mb_max']['mean']:.1f} | "
            f"{g['loop_lag_p99_max']['mean']:.1f} | {g['db_pool_size_sum']['mean']:.1f} | "
            f"{g['db_pool_max_checkedout_sum']['mean']:.1f} | {g['db_pool_max_overflow_sum']['mean']:.1f} | "
            f"{g['db_pool_potential_connections']['mean']:.0f} | {g['redis_pool_max_connections_total']['mean']:.0f} | "
            f"{g['redis_pool_max_in_use_sum']['mean']:.1f} | {g['redis_pool_peak_connections_sum']['mean']:.1f} | "
            f"{g['pg_mean_exec_ms']['mean']:.2f} | {g['redis_peak_mb']['mean']:.1f} | {g['db_size_mb']['mean']:.1f} |"
        )

    if otp:
        lines += ["", "## OTP provider calls and prevented calls", ""]
        lines += [
            "| candidate | tag | n | accepted in measure (mean±sd) | prevented in measure (mean±sd) | provider calls in measure | provider calls full run (warm-up+measure+cooldown) | full-run calls == full-run 2xx |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for o in otp:
            lines.append(
                f"| {o['candidate']} | {o['tag']} | {o['n']} | {fmt_stats(o['provider_calls_in_measure'])} | "
                f"{fmt_stats(o['prevented_in_measure'])} | {o['provider_calls_in_measure']['mean']:.1f} | "
                f"{o['provider_calls_full_run']['mean']:.1f} | {o['provider_calls_match_run_ok_all']} |"
            )
    (VALID / "tables.md").write_text("\n".join(lines) + "\n")

    # ---------------- repeatability.md ----------------
    rlines = [
        "# Repeatability analysis",
        "",
        "Across-repeat statistics use sample stdev (`n-1`) and coefficient of variation "
        "`CV = stdev / mean * 100`. Each configuration group was repeated at least 5 times "
        "with identical protocol and infrastructure settings.",
        "",
        "## Summary",
        "",
        f"- Repeated groups: {rep_summary['repeated_groups']}",
        f"- RPS 2xx CV%: mean {rep_summary['rps_ok_cv_pct']['mean']:.2f}, median {rep_summary['rps_ok_cv_pct']['median']:.2f}, max {rep_summary['rps_ok_cv_pct']['max']:.2f}",
        f"- RPS total CV%: mean {rep_summary['rps_total_cv_pct']['mean']:.2f}, median {rep_summary['rps_total_cv_pct']['median']:.2f}, max {rep_summary['rps_total_cv_pct']['max']:.2f}",
        f"- p95 2xx latency CV%: mean {rep_summary['p95_ok_ms_cv_pct']['mean']:.2f}, median {rep_summary['p95_ok_ms_cv_pct']['median']:.2f}, max {rep_summary['p95_ok_ms_cv_pct']['max']:.2f}",
        f"- Groups with RPS 2xx CV ≤5%: {rep_summary['groups_rps_ok_cv_le_5pct']}/{rep_summary['repeated_groups']}; ≤10%: {rep_summary['groups_rps_ok_cv_le_10pct']}/{rep_summary['repeated_groups']}; >15%: {rep_summary['groups_rps_ok_cv_gt_15pct']}/{rep_summary['repeated_groups']}",
        "",
        "## Per-group repeatability",
        "",
        "| candidate | mode | identity | VUs | workers | n | RPS 2xx mean±sd (CV%) | RPS 429 mean±sd (CV%) | p95 2xx mean±sd (CV%) | p95 429 mean±sd (CV%) | CPU% mean±sd (CV%) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for x in sorted(rep_groups, key=lambda r: sort_key(group_key({**r, "n": 0}))):
        m = x["metrics"]
        rlines.append(
            f"| {x['candidate']} | {x['mode']} | {x['identity']} | {x['vus']} | {x['workers']} | {x['n']} | "
            f"{m['rps_ok']['mean']:.1f} ± {m['rps_ok']['stdev']:.1f} ({m['rps_ok']['cv_pct']:.1f}%) | "
            f"{m['rps_429']['mean']:.1f} ± {m['rps_429']['stdev']:.1f} ({m['rps_429']['cv_pct']:.1f}%) | "
            f"{m['p95_ok_ms']['mean']:.1f} ± {m['p95_ok_ms']['stdev']:.1f} ({m['p95_ok_ms']['cv_pct']:.1f}%) | "
            f"{m['p95_429_ms']['mean']:.1f} ± {m['p95_429_ms']['stdev']:.1f} ({m['p95_429_ms']['cv_pct']:.1f}%) | "
            f"{m['cpu_percent_mean_measure']['mean']:.1f} ± {m['cpu_percent_mean_measure']['stdev']:.1f} ({m['cpu_percent_mean_measure']['cv_pct']:.1f}%) |"
        )
    worst = sorted(rep_groups, key=lambda r: -r["metrics"]["rps_ok"]["cv_pct"])[:10]
    rlines += ["", "## Largest RPS 2xx variability (top 10)", ""]
    rlines += ["| candidate | mode | identity | VUs | workers | n | RPS 2xx mean | stdev | CV% |", "|---|---|---|---|---|---|---|---|---|"]
    for x in worst:
        s = x["metrics"]["rps_ok"]
        rlines.append(
            f"| {x['candidate']} | {x['mode']} | {x['identity']} | {x['vus']} | {x['workers']} | {x['n']} | "
            f"{s['mean']:.1f} | {s['stdev']:.1f} | {s['cv_pct']:.1f} |"
        )
    rlines += [
        "",
        "## Interpretation notes",
        "",
        "- Fixed-window quotas reset 60 s after the first hit in each window; a 30 s warm-up + "
        "120 s measurement crosses two or three window boundaries depending on when the key "
        "was created, so accepted counts for quota-bound modes include boundary effects and "
        "can vary slightly between repeats. Rejected RPS and total RPS are less affected.",
        "- The host also ran Postgres and Redis in Docker Desktop on the same machine; CPU "
        "sharing limits absolute throughput and adds run-to-run noise, as shown by the "
        "baseline CV. Comparisons should use medians/means and spreads together.",
        "- Latency percentiles are recorded per run by k6 and then averaged across repeats; "
        "they are not pooled percentiles.",
    ]
    (VALID / "repeatability.md").write_text("\n".join(rlines) + "\n")

    # ---------------- failures.md ----------------
    fpath = MACH / "failures.json"
    if fpath.exists():
        fdata = json.loads(fpath.read_text())
        flines = [
            "# Redis failure and recovery validation",
            "",
            f"Generated from `validation-results/machine-readable/failures.json` "
            f"({len(fdata.get('rows', []))} rows).",
            "",
            "Notes:",
            "",
        ]
        flines += [f"- {n}" for n in fdata.get("notes", [])]
        flines += [
            "",
            "## Outcome matrix",
            "",
            "| scenario | candidate | fail mode | workers | 2xx | 429 | 4xx | 5xx | transport err | latency mean / p95 / max ms | provider calls | redis up ms | app recovered ms | quota after recovery | extra |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in fdata.get("rows", []):
            counts = r.get("counts")
            if counts is None:
                counts = {}
                if "second_burst" in r:
                    counts = r["second_burst"]
            lat = r.get("latency_ms") or {}
            q = r.get("quota_burst_after_recovery")
            qtext = (
                f"{q['2xx']} 2xx / {q['429']} 429 / other {q['other']}" if q else "–"
            )
            extra = []
            if "overshoot" in r:
                extra.append(f"accepted {r['accepted_total']} vs 300 exact; overshoot {r['overshoot']}")
            if "first_burst" in r:
                extra.append(f"first {r['first_burst']}; second {r['second_burst']}")
            if "probe_status_after_recovery" in r:
                extra.append(f"probe status {r['probe_status_after_recovery']}")
            if "warmup_status" in r:
                extra.append(f"warmup {r['warmup_status']}")
            if "accepted" in r:
                extra.append(
                    f"accepted {r['accepted']}; provider calls == accepted: "
                    f"{r.get('provider_calls_equal_accepted')}"
                )
            flines.append(
                f"| {r['scenario']} | {r['candidate']} | {r.get('fail_mode', '')} | {r.get('workers', '')} | "
                f"{counts.get('2xx', '')} | {counts.get('429', '')} | {counts.get('other_4xx', '')} | "
                f"{counts.get('5xx', '')} | {counts.get('transport_errors', '')} | "
                f"{lat.get('mean', '')}/{lat.get('p95', '')}/{lat.get('max', '')} | {r.get('provider_calls', '–')} | "
                f"{r.get('redis_up_ms', '–')} | {r.get('app_recovered_ms', '–')} | {qtext} | {'; '.join(extra) or '–'} |"
            )
        (VALID / "failures.md").write_text("\n".join(flines) + "\n")

    # ---------------- correctness.md ----------------
    if correctness:
        clines = [
            "# Correctness test results",
            "",
            "Source: `validation-results/machine-readable/correctness.xml` (pytest JUnit XML).",
            "",
            f"- Tests: {correctness['totals']['tests']}, failures: {correctness['totals']['failures']}, "
            f"errors: {correctness['totals']['errors']}, skipped: {correctness['totals']['skipped']}, "
            f"time: {correctness['totals']['time']} s",
            "",
        ]
        by_mod: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "failed": 0, "error": 0, "skipped": 0})
        for c in correctness["cases"]:
            by_mod[c["classname"]][c["status"]] = by_mod[c["classname"]].get(c["status"], 0) + 1
        clines += ["| module | passed | failed | error | skipped |", "|---|---|---|---|---|"]
        for mod in sorted(by_mod):
            b = by_mod[mod]
            clines.append(f"| {mod} | {b.get('passed', 0)} | {b.get('failed', 0)} | {b.get('error', 0)} | {b.get('skipped', 0)} |")
        failed = [c for c in correctness["cases"] if c["status"] in ("failed", "error")]
        if failed:
            clines += ["", "## Failures", ""]
            for c in failed:
                clines.append(f"- `{c['classname']}::{c['name']}` — {c['status']}: {c['message'][:200]}")
        else:
            clines += ["", "All collected tests passed."]
        (VALID / "correctness.md").write_text("\n".join(clines) + "\n")

    # Compact validation section for summary.md (appended by scripts/summarize.py).
    compact_cols = [
        "candidate",
        "mode",
        "identity",
        "vus",
        "workers",
        "n",
        "RPS 2xx (mean±sd)",
        "RPS 429 (mean±sd)",
        "RPS err",
        "RPS total",
        "2xx share",
        "p95 2xx ms",
        "p95 429 ms",
        "p95 err ms",
        "Redis ops/req",
        "Redis us/call",
        "app CPU%",
    ]

    def compact_table(rows: list[dict[str, Any]]) -> list[str]:
        def key(g: dict[str, Any]) -> tuple[Any, ...]:
            return (
                MODE_ORDER.index(g["mode"]) if g["mode"] in MODE_ORDER else 99,
                CAND_ORDER.index(g["candidate"]) if g["candidate"] in CAND_ORDER else 99,
                str(g["identity"]),
                g["vus"] or 0,
                g["workers"] or 0,
            )

        out = [
            "| " + " | ".join(compact_cols) + " |",
            "|" + "---|" * len(compact_cols),
        ]
        for g in sorted(rows, key=key):
            lat = g["latency_ms"]
            out.append(
                f"| {g['candidate']} | {g['mode']} | {g['identity']} | {g['vus']} | {g['workers']} | "
                f"{g['n']} | {fmt_stats(g['rps_ok'])} | {fmt_stats(g['rps_429'])} | "
                f"{g['rps_error']['mean']:.1f} | {g['rps_total']['mean']:.1f} | "
                f"{g['counts']['ok_share'] * 100:.1f}% | "
                f"{lat['lat_ok_ms.p95']['mean']:.1f} | {lat['lat_429_ms.p95']['mean']:.1f} | "
                f"{lat['lat_error_ms.p95']['mean']:.1f} | {g['redis_ops_per_request']['mean']:.2f} | "
                f"{g['redis_usec_per_call_weighted']['mean']:.2f} | "
                f"{g['cpu_percent_mean_measure']['mean']:.0f} |"
            )
        return out

    slines = [
        "# Validation phase summary",
        "",
        f"Generated from {len(runs)} runs / {len(groups)} groups at 30 s warm-up + "
        "120 s measurement + 10 s cooldown, 5 repeats per group, 4 isolated lanes "
        "(shared host CPU; see `validation-results/README.md` for isolation, pool "
        "configuration, identity/auth, proxy and OTP definitions, and "
        "`validation-results/report.md` for the production-candidate answers).",
        "",
        "All RPS columns are measured separately: `RPS 2xx` is accepted/successful "
        "throughput, `RPS 429` is rejected throughput, `RPS total` is the sum and "
        "is not labeled application throughput. Values are mean ± sample stdev "
        "across repeats. Full per-group mean/median/stdev, latency percentiles, "
        "Redis command breakdown, resource utilization and repeatability are in "
        "`validation-results/tables.md`, `repeatability.md`, `failures.md` and "
        "`correctness.md`.",
        "",
        "## Core comparison (VUs=50, workers=1)",
        "",
    ]
    slines += compact_table([g for g in groups if g["tag"] == "core"])
    slines += ["", "## Identity workload profiles (dual IP+user, VUs=50, workers=1)", ""]
    slines += compact_table([g for g in groups if g["tag"] == "identity"])
    slines += ["", "## Concurrency sweep (ip mode, workers=1; VU=50 is in core)", ""]
    slines += compact_table([g for g in groups if g["tag"] == "vus"])
    slines += ["", "## Worker scaling (ip mode except baseline off; VU=50)", ""]
    slines += compact_table([g for g in groups if g["tag"] == "workers"])
    slines += [
        "",
        "## Repeatability and correctness",
        "",
        f"- Repeated groups: {rep_summary['repeated_groups']}; RPS 2xx CV% mean "
        f"{rep_summary['rps_ok_cv_pct']['mean']:.2f}, median "
        f"{rep_summary['rps_ok_cv_pct']['median']:.2f}, max "
        f"{rep_summary['rps_ok_cv_pct']['max']:.2f}; groups with CV ≤10%: "
        f"{rep_summary['groups_rps_ok_cv_le_10pct']}/{rep_summary['repeated_groups']}.",
    ]
    if correctness:
        slines.append(
            f"- Deterministic correctness suite: {correctness['totals']['tests']} tests, "
            f"{correctness['totals']['failures']} failures, {correctness['totals']['errors']} errors."
        )
    if (MACH / "failures.json").exists():
        fdata = json.loads((MACH / "failures.json").read_text())
        slines.append(
            f"- Redis failure/recovery scenarios recorded: {len(fdata.get('rows', []))} "
            "rows in `validation-results/failures.md`."
        )
    (VALID / "summary-section.md").write_text("\n".join(slines) + "\n")

    print(
        f"wrote validation tables from {len(runs)} runs / {len(groups)} groups; "
        f"repeated groups={len(rep_groups)}; correctness={'yes' if correctness else 'no'}"
    )


if __name__ == "__main__":
    main()
