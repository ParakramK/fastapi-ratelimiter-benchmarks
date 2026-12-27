"""Aggregate raw result.json files into summary.md (tables for results.md)."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results" / "raw"
OUT = ROOT / "summary.md"

MODES = ["off", "minimal", "ip", "user", "dual", "endpoint", "high"]
CAND_ORDER = ["baseline", "redis_sdk", "slowapi", "limits_direct"]


def load() -> list[dict[str, Any]]:
    out = []
    for p in sorted(RAW.glob("*/*/result.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        if not d.get("summary"):
            continue
        out.append(d)
    return out


def med(xs: list[float]) -> float:
    return statistics.median(xs) if xs else 0.0


def window(ok: int, limited: int, total_ms: float) -> None:
    pass


def agg(runs: list[dict[str, Any]]) -> dict[str, Any]:
    s = [r["summary"] for r in runs]
    metrics = [r.get("monitor", {}) for r in runs]
    workers = [w for r in runs for w in r.get("workers_metrics", [])]
    redis_cmds: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        for name, st in r.get("redis_after", {}).get("commands", {}).items():
            redis_cmds[name].append(st)
    loop_p99 = [w.get("loop_lag_ms", {}).get("p99", 0) for w in workers if "loop_lag_ms" in w]
    pool_max = [w.get("db_pool", {}).get("max_checkedout", 0) for w in workers if "db_pool" in w]
    rps_total = [x["rps_total"] for x in s]
    rps_ok = [x["rps_ok"] for x in s]
    rps_429 = [x["rps_429"] for x in s]
    ok = [x["ok"] for x in s]
    lim = [x["limited_429"] for x in s]
    other = [x["other"] for x in s]

    def lat(name: str, q: str) -> float:
        return med([x[name].get(q, 0) for x in s if x[name].get("count", 0) > 0])

    ok_counts = sum(ok)
    lim_counts = sum(lim)
    return {
        "n": len(runs),
        "rps_total": med(rps_total),
        "rps_total_min": min(rps_total),
        "rps_total_max": max(rps_total),
        "rps_ok": med(rps_ok),
        "rps_429": med(rps_429),
        "ok": sum(ok),
        "limited": sum(lim),
        "other": sum(other),
        "ok_share": (ok_counts / (ok_counts + lim_counts)) if (ok_counts + lim_counts) else 0.0,
        "p50_ok": lat("lat_ok_ms", "med"),
        "p95_ok": lat("lat_ok_ms", "p95"),
        "p99_ok": lat("lat_ok_ms", "p99"),
        "p50_429": lat("lat_429_ms", "med"),
        "p95_429": lat("lat_429_ms", "p95"),
        "p99_429": lat("lat_429_ms", "p99"),
        "cpu_mean": med([m.get("cpu_percent_mean", 0) for m in metrics]),
        "rss_max": med([m.get("rss_mb_max", 0) for m in metrics]),
        "loop_p99": med(loop_p99),
        "pool_max": max(pool_max) if pool_max else 0,
        "redis_cmds": {
            k: {
                "calls": med([x["calls"] for x in v]),
                "usec_per_call": med([x["usec_per_call"] for x in v]),
            }
            for k, v in redis_cmds.items()
        },
    }


def fmt_redis(cmds: dict[str, Any]) -> str:
    parts = [f"{k} {v['usec_per_call']:.2f}us" for k, v in sorted(cmds.items())]
    return ", ".join(parts) if parts else "–"


def section_protocol(runs: list[dict[str, Any]]) -> None:
    seen = {}
    for r in runs:
        c = r["config"]
        seen[(c["tag"], c["warmup"], c["measure"], c["cooldown"])] = True
    lines = ["## Run protocols", "", "| tag | warm-up s | measure s | cooldown s |", "|---|---|---|---|"]
    for tag, w, m, cd in sorted(seen):
        lines.append(f"| {tag} | {w} | {m} | {cd} |")
    OUT_TEXT.append("\n".join(lines))


def section_grouped(runs: list[dict[str, Any]], tag: str | None = None) -> None:
    if tag is not None:
        runs = [r for r in runs if r["config"]["tag"] == tag]
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        c = r["config"]
        key = (c["tag"], c["vus"], c["workers"], c["mode"], c["candidate"])
        groups[key].append(r)
    for (tg, vus, workers, mode, cand) in sorted(
        groups, key=lambda k: (k[0], k[1], k[2], CAND_ORDER.index(k[4]) if k[4] in CAND_ORDER else 9, MODES.index(k[3]) if k[3] in MODES else 9)
    ):
        pass
    return groups


def table(runs: list[dict[str, Any]], tag: str | None = None, show_vus: bool = False, show_workers: bool = False) -> list[str]:
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        c = r["config"]
        if tag is not None and c["tag"] != tag:
            continue
        key = (
            c["tag"],
            c["mode"],
            c["candidate"],
            c["vus"] if show_vus else None,
            c["workers"] if show_workers else None,
        )
        groups[key].append(r)

    def sort_key(k: tuple) -> tuple:
        tg, mode, cand = k[0], k[1], k[2]
        vus = k[3] if show_vus else 0
        workers = k[4] if show_workers else 0
        return (
            MODES.index(mode) if mode in MODES else 9,
            CAND_ORDER.index(cand) if cand in CAND_ORDER else 9,
            vus or 0,
            workers or 0,
        )

    head = "| mode | candidate |"
    if show_vus:
        head += " VUs |"
    if show_workers:
        head += " workers |"
    head += " n | RPS total (min–max) | RPS 2xx | RPS 429 | 2xx share | p50 2xx ms | p95 2xx ms | p99 2xx ms | p95 429 ms | app CPU % | loop p99 ms | pool max | Redis usec/call |"
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for key in sorted(groups, key=sort_key):
        tg, mode, cand, vus, workers = key
        a = agg(groups[key])
        rps = f"{a['rps_total']:.0f} ({a['rps_total_min']:.0f}–{a['rps_total_max']:.0f})"
        row = f"| {mode} | {cand} |"
        if show_vus:
            row += f" {vus} |"
        if show_workers:
            row += f" {workers} |"
        row += (
            f" {a['n']} | {rps} | {a['rps_ok']:.0f} | {a['rps_429']:.0f} | {a['ok_share'] * 100:.0f}% |"
            f" {a['p50_ok']:.1f} | {a['p95_ok']:.1f} | {a['p99_ok']:.1f} |"
            f" {a['p95_429']:.1f} | {a['cpu_mean']:.0f} | {a['loop_p99']:.1f} | {a['pool_max']} | {fmt_redis(a['redis_cmds'])} |"
        )
        lines.append(row)
    return lines


def pg_section(runs: list[dict[str, Any]]) -> list[str]:
    picks = []
    for tag in ("core-full", "core-fast"):
        for cand, mode in [
            ("baseline", "off"),
            ("redis_sdk", "minimal"),
            ("redis_sdk", "endpoint"),
            ("slowapi", "ip"),
            ("limits_direct", "ip"),
            ("redis_sdk", "ip"),
        ]:
            for r in runs:
                c = r["config"]
                if c["tag"] == tag and c["candidate"] == cand and c["mode"] == mode and c["vus"] == 50:
                    picks.append(r)
                    break
        if picks:
            break
    lines = [
        "### Database / Redis snapshot (selected VU=50 runs, 2xx+429 during full k6 run)",
        "",
        "| candidate | mode | orders added | DB size MiB | Redis peak MiB | Redis top commands (calls, us/call) | top PG statements by total exec ms (calls, mean ms) |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in picks:
        c = r["config"]
        pg = r.get("postgres", {})
        rs = r.get("redis_after", {})
        added = max(0, pg.get("orders_count", 0) - 20000)
        stmts = pg.get("statements", [])[:4]
        top_pg = "; ".join(
            f"{s['query'][:70]} ({s['calls']}, {s['mean_exec_ms']:.2f})" for s in stmts
        )
        cmds = rs.get("commands", {})
        top_redis = ", ".join(
            f"{k} {v['calls']}/{v['usec_per_call']:.2f}"
            for k, v in sorted(cmds.items(), key=lambda kv: -kv[1]["calls"])[:5]
        )
        lines.append(
            f"| {c['candidate']} | {c['mode']} | {added} | {pg.get('db_size_bytes', 0) / 1048576:.1f} |"
            f" {rs.get('used_memory_peak_bytes', 0) / 1048576:.1f} | {top_redis or '–'} | {top_pg or '–'} |"
        )
    return lines


def marker_replace(text: str, name: str, body: list[str]) -> str:
    start, end = f"<!-- {name}_START -->", f"<!-- {name}_END -->"
    if start in text and end in text:
        a = text.index(start) + len(start)
        b = text.index(end)
        text = text[:a] + "\n" + "\n".join(body) + "\n" + text[b:]
    return text


def fill_report(runs: list[dict[str, Any]]) -> None:
    path = ROOT / "results.md"
    if not path.exists():
        return
    text = path.read_text()
    core = [r for r in runs if r["config"]["tag"] == "core-fast"]
    vus = [r for r in runs if r["config"]["tag"] == "vus-fast"]
    workers = [r for r in runs if r["config"]["tag"] == "workers-fast"]
    perf: list[str] = []
    if core:
        perf.append("### Core comparison (VUs=50, 1 worker) — scenarios A–F, H")
        perf.append("")
        perf.append("One `core-fast` run each. Scenario G is the 2xx/429 split shown in the rejecting rows (`ip`, `user`, `dual`).")
        perf.append("")
        perf.extend(table(core))
        perf.append("")
    if vus:
        perf.append("### Concurrency sweep (1 worker; modes IP / user / dual)")
        perf.append("")
        perf.append("2 s warm-up + 5 s measure; no quota is exhausted in this window at these VUs (5 s × ≈550 RPS < 50 IP × 300/min), so all requests are 2xx. Redis usec/call is server-wide across the 3 parallel mode jobs (approximate); throughput and latency are per run.")
        perf.append("")
        perf.extend(table(vus, show_vus=True))
        perf.append("")
    if workers:
        perf.append("### Worker sweep (VUs=50, IP mode)")
        perf.append("")
        perf.append("3 s warm-up + 8 s measure, sequential. `workers` is Uvicorn `--workers`.")
        perf.append("")
        perf.extend(table(workers, show_workers=True))
        perf.append("")
    text = marker_replace(text, "PERF_TABLES", perf)
    text = marker_replace(text, "DB_TABLES", pg_section(runs))
    path.write_text(text)


def main() -> None:
    global OUT_TEXT
    runs = load()
    OUT_TEXT = ["# Generated benchmark tables", "", f"Source: {len(runs)} raw runs under results/raw/.", ""]
    OUT_TEXT.append("## Protocols")
    OUT_TEXT.append("| tag | warm-up s | measure s | cooldown s |")
    OUT_TEXT.append("|---|---|---|---|")
    protos = sorted({(r["config"]["tag"], r["config"]["warmup"], r["config"]["measure"], r["config"]["cooldown"]) for r in runs})
    for tag, w, m, cd in protos:
        OUT_TEXT.append(f"| {tag} | {w} | {m} | {cd} |")
    OUT_TEXT.append("")

    tags = sorted({r["config"]["tag"] for r in runs})
    for tag in tags:
        sub = [r for r in runs if r["config"]["tag"] == tag]
        vus_vals = sorted({r["config"]["vus"] for r in sub})
        worker_vals = sorted({r["config"]["workers"] for r in sub})
        OUT_TEXT.append(f"## Tag `{tag}`")
        OUT_TEXT.append("")
        if len(vus_vals) == 1 and len(worker_vals) == 1:
            OUT_TEXT.append(f"VUs={vus_vals[0]}, workers={worker_vals[0]}. Cells are per-run or median across repeats; RPS min–max in parentheses.")
            OUT_TEXT.append("")
            OUT_TEXT.extend(table(runs, tag=tag))
        else:
            if len(vus_vals) > 1:
                OUT_TEXT.append("### Concurrency sweep")
                OUT_TEXT.append("")
                OUT_TEXT.extend(table(runs, tag=tag, show_vus=True))
                OUT_TEXT.append("")
            if len(worker_vals) > 1:
                OUT_TEXT.append("### Worker sweep")
                OUT_TEXT.append("")
                OUT_TEXT.extend(table(runs, tag=tag, show_workers=True))
                OUT_TEXT.append("")
        OUT_TEXT.append("")

    OUT_TEXT.append("## Database / Redis impact")
    OUT_TEXT.append("")
    OUT_TEXT.extend(pg_section(runs))
    OUT_TEXT.append("")
    section = ROOT / "validation-results" / "summary-section.md"
    if section.exists():
        OUT_TEXT.append(section.read_text().rstrip())
        OUT_TEXT.append("")
    OUT.write_text("\n".join(OUT_TEXT) + "\n")
    fill_report(runs)
    print(f"wrote {OUT} from {len(runs)} runs")


OUT_TEXT: list[str] = []

if __name__ == "__main__":
    main()
