"""Out-of-band environment measurements for one benchmark run.

Called by scripts/run_benchmarks.py before and after k6; nothing here runs on
the measured request path.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from typing import Any

import asyncpg
import redis

REDIS_URL = os.getenv("BENCH_REDIS_URL", "redis://127.0.0.1:6379/0")
PG_DSN = os.getenv("BENCH_PG_DSN", "postgresql://bench:bench@127.0.0.1:15432/bench")
REDIS_CONTAINER = os.getenv("BENCH_REDIS_CONTAINER", "bench-redis")

_REDIS_COMMANDS = (
    "increx",
    "eval",
    "evalsha",
    "get",
    "set",
    "incrby",
    "expire",
    "pexpire",
    "pttl",
    "ttl",
    "exists",
)


def redis_config() -> dict[str, Any]:
    """Read-only Redis server configuration relevant to benchmark interpretation."""
    r = redis.Redis.from_url(REDIS_URL)
    try:
        keys = (
            "maxclients",
            "timeout",
            "tcp-keepalive",
            "appendonly",
            "appendfsync",
            "maxmemory",
            "maxmemory-policy",
            "slowlog-log-slower-than",
            "latency-tracking",
            "save",
        )
        cfg = r.config_get(*keys)
        info = r.info("server")
        clients = r.info("clients")
        return {
            "redis_version": info.get("redis_version"),
            "config": {k: v for k, v in cfg.items() if k in keys},
            "maxclients": clients.get("maxclients", cfg.get("maxclients")),
        }
    finally:
        r.close()


def redis_prepare() -> dict[str, Any]:
    r = redis.Redis.from_url(REDIS_URL)
    try:
        r.flushdb()
        r.config_resetstat()
        info = r.info("memory")
        return {
            "used_memory_bytes": info.get("used_memory"),
            "used_memory_human": info.get("used_memory_human"),
        }
    finally:
        r.close()


def redis_snapshot() -> dict[str, Any]:
    r = redis.Redis.from_url(REDIS_URL)
    try:
        info = r.info()
        cmdstats = r.info("commandstats")
        slow = r.slowlog_len()
    finally:
        r.close()
    commands: dict[str, dict[str, float]] = {}
    for name, stats in cmdstats.items():
        short = name.removeprefix("cmdstat_")
        if short not in _REDIS_COMMANDS:
            continue
        commands[short] = {
            "calls": stats.get("calls", 0),
            "usec": stats.get("usec", 0),
            "usec_per_call": round(float(stats.get("usec_per_call", 0.0)), 3),
        }
    used = info.get("used_memory", 0)
    peak = info.get("used_memory_peak", 0)
    return {
        "used_memory_bytes": used,
        "used_memory_peak_bytes": peak,
        "connected_clients": info.get("connected_clients"),
        "blocked_clients": info.get("blocked_clients"),
        "total_commands_processed": info.get("total_commands_processed"),
        "keyspace_hits": info.get("keyspace_hits", 0),
        "keyspace_misses": info.get("keyspace_misses", 0),
        "rejected_connections": info.get("rejected_connections", 0),
        "evicted_keys": info.get("evicted_keys", 0),
        "slowlog_len": slow,
        "commands": commands,
    }


async def _pg_reset() -> None:
    conn = await asyncpg.connect(PG_DSN)
    try:
        await conn.execute("SELECT pg_stat_statements_reset()")
    finally:
        await conn.close()


async def _pg_state(reset: bool) -> dict[str, Any]:
    conn = await asyncpg.connect(PG_DSN)
    try:
        if reset:
            await conn.execute("SELECT pg_stat_statements_reset()")
            return {}
        size = await conn.fetchval("SELECT pg_database_size(current_database())")
        orders = await conn.fetchval("SELECT count(*) FROM orders")
        conns = await conn.fetchval(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
        )
        rows = await conn.fetch(
            """
            SELECT query, calls, total_exec_time, mean_exec_time, rows
            FROM pg_stat_statements
            ORDER BY total_exec_time DESC
            LIMIT 25
            """
        )
        totals = await conn.fetchrow(
            """
            SELECT coalesce(sum(calls), 0) AS calls,
                   coalesce(sum(total_exec_time), 0) AS total_exec_ms
            FROM pg_stat_statements
            """
        )
        total_calls = int(totals["calls"])
        total_exec_ms = float(totals["total_exec_ms"])
        return {
            "db_size_bytes": int(size),
            "orders_count": int(orders),
            "connections": int(conns),
            "pg_total_calls": total_calls,
            "pg_total_exec_ms": round(total_exec_ms, 3),
            "pg_mean_exec_ms": round(total_exec_ms / total_calls, 4)
            if total_calls
            else 0.0,
            "statements": [
                {
                    "query": " ".join(r["query"].split())[:220],
                    "calls": int(r["calls"]),
                    "total_exec_ms": round(float(r["total_exec_time"]), 3),
                    "mean_exec_ms": round(float(r["mean_exec_time"]), 4),
                    "rows": int(r["rows"]),
                }
                for r in rows
            ],
        }
    finally:
        await conn.close()


def pg_prepare() -> None:
    asyncio.run(_pg_reset())


def pg_snapshot() -> dict[str, Any]:
    return asyncio.run(_pg_state(reset=False))


def docker_stats() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        proc = subprocess.run(
            [
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{json .}}",
                "bench-postgres",
                REDIS_CONTAINER,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        for line in proc.stdout.splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            out.append(
                {
                    "name": d.get("Name"),
                    "cpu_percent": d.get("CPUPerc"),
                    "mem_usage": d.get("MemUsage"),
                    "mem_percent": d.get("MemPerc"),
                }
            )
    except Exception as exc:  # docker stats is informational only
        out.append({"error": str(exc)})
    return out
