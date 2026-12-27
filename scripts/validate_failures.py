"""Runtime Redis failure/recovery validation with recorded latency and statuses.

Runs real Uvicorn servers against Postgres/Redis, pauses/stops/restarts the
Redis container, and writes machine-readable results to
validation-results/machine-readable/failures.json. Run sequentially (it controls
bench-redis); do not run while benchmarks are active.

  uv run python scripts/validate_failures.py
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.conftest import (  # noqa: E402
    CANDIDATES,
    REDIS_URL,
    aburst,
    auth_headers,
    product,
    redis_client,
    run_server,
)

OUT = ROOT / "validation-results" / "machine-readable" / "failures.json"
DEAD_REDIS = "redis://127.0.0.1:16399/0"
DEAD_ENV = {
    "REDIS_URL": DEAD_REDIS,
    "REDIS_SOCKET_TIMEOUT": "0.3",
    "REDIS_SOCKET_CONNECT_TIMEOUT": "0.3",
}
PAUSE_ENV = {"REDIS_SOCKET_TIMEOUT": "0.3", "REDIS_SOCKET_CONNECT_TIMEOUT": "0.3"}
OUTAGE_ENV = {"REDIS_SOCKET_TIMEOUT": "0.4", "REDIS_SOCKET_CONNECT_TIMEOUT": "0.4"}
METRICS_DIR = Path(
    tempfile.mkdtemp(
        prefix="validation-failures-",
        dir="/private/var/folders/12/vt8ytf_12dl0hs_8xzzkbxkc0000gn/T/opencode",
    )
)


def _docker(*args: str, check: bool = True) -> None:
    subprocess.run(["docker", *args], check=check, capture_output=True, text=True)


def _redis_up(timeout: float = 20.0) -> float:
    t0 = time.perf_counter()
    r = redis_client()
    try:
        while time.perf_counter() - t0 < timeout:
            try:
                if r.ping():
                    return (time.perf_counter() - t0) * 1000.0
            except Exception:
                time.sleep(0.05)
        raise TimeoutError("redis did not come back")
    finally:
        r.close()


def _flush() -> None:
    try:
        r = redis_client()
        r.flushdb()
        r.close()
    except Exception:
        pass


def _counts(codes: list[int]) -> dict[str, int]:
    return {
        "2xx": sum(1 for c in codes if 200 <= c < 300),
        "429": sum(1 for c in codes if c == 429),
        "other_4xx": sum(1 for c in codes if 400 <= c < 500 and c != 429),
        "5xx": sum(1 for c in codes if c >= 500),
        "transport_errors": sum(1 for c in codes if c == 0),
    }


async def _timed(
    base: str,
    specs: list[tuple[str, str, dict[str, str], Any]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Concurrent requests returning status + client-side latency."""
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=200)
    async with httpx.AsyncClient(base_url=base, timeout=timeout, limits=limits) as client:

        async def one(spec: tuple[str, str, dict[str, str], Any]) -> dict[str, Any]:
            method, path, headers, body = spec
            t0 = time.perf_counter()
            try:
                r = await client.request(method, path, headers=headers, json=body)
                return {
                    "status": r.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "error": None,
                }
            except Exception as exc:
                return {
                    "status": 0,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "error": type(exc).__name__,
                }

        return await asyncio.gather(*(one(s) for s in specs))


def _outcomes(responses: list[dict[str, Any]]) -> dict[str, Any]:
    codes = [int(r["status"]) for r in responses]
    lat = sorted(float(r["latency_ms"]) for r in responses)
    errors = sorted({r["error"] for r in responses if r.get("error")})

    def pct(p: float) -> float:
        if not lat:
            return 0.0
        return round(lat[min(len(lat) - 1, int(p * len(lat)))], 2)

    return {
        "counts": _counts(codes),
        "latency_ms": {
            "n": len(lat),
            "mean": round(sum(lat) / len(lat), 2) if lat else 0.0,
            "min": round(lat[0], 2) if lat else 0.0,
            "p50": pct(0.50),
            "p95": pct(0.95),
            "max": round(lat[-1], 2) if lat else 0.0,
        },
        "transport_errors": errors,
    }


def _provider_calls(metrics_dir: Path) -> int:
    total = 0
    for f in sorted(metrics_dir.glob("app-*.json")):
        try:
            total += int(json.loads(f.read_text()).get("otp_provider_calls", 0))
        except Exception:
            pass
    return total


def _redis_has_ip_key(ip: str) -> bool:
    try:
        r = redis_client()
        try:
            return any(ip.encode() in k for k in r.keys("*"))
        finally:
            r.close()
    except Exception:
        return False


def _key_probe(base: str, ip: str) -> tuple[int, bool]:
    try:
        r = httpx.get(
            f"{base}/products?page_size=1",
            headers={"X-Forwarded-For": ip},
            timeout=3.0,
        )
        return r.status_code, _redis_has_ip_key(ip)
    except httpx.HTTPError:
        return 0, False


def scenario_unavailable_before_startup() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for cand in CANDIDATES:
        modes = [
            ("open", {"RATE_FAIL_MODE": "open"}),
            ("closed", {"RATE_FAIL_MODE": "closed"}),
        ]
        if cand == "slowapi":
            modes = [
                ("default (swallow_errors=0)", {"RATE_FAIL_MODE": "open"}),
                ("swallow_errors=1", {"SLOWAPI_SWALLOW_ERRORS": "1"}),
            ]
        for label, extra in modes:
            specs = [product(f"10.80.0.{i + 1}") for i in range(5)]
            with run_server(cand, "ip", env=DEAD_ENV | extra) as base:
                responses = asyncio.run(_timed(base, specs, timeout=10))
            row = {
                "scenario": "unavailable_before_startup",
                "candidate": cand,
                "mode": "ip",
                "fail_mode": label,
                "workers": 1,
                **_outcomes(responses),
            }
            rows.append(row)
    # OTP endpoint fails closed even with global fail mode open.
    for cand in CANDIDATES:
        mdir = METRICS_DIR / f"otp-dead-{cand}"
        env = DEAD_ENV | {"RATE_FAIL_MODE": "open", "METRICS_DIR": str(mdir)}
        spec = (
            "POST",
            "/otp/request?phone=%2B15550000077",
            {"X-Forwarded-For": "10.80.1.1", **auth_headers(1)},
            None,
        )
        with run_server(cand, "otp", env=env) as base:
            responses = asyncio.run(_timed(base, [spec], timeout=10))
        rows.append(
            {
                "scenario": "otp_fail_closed_redis_unavailable",
                "candidate": cand,
                "mode": "otp",
                "fail_mode": "open (per-rule fail_closed)",
                "workers": 1,
                "provider_calls": _provider_calls(mdir),
                **_outcomes(responses),
            }
        )
        # healthy comparison: one provider call per accepted request
        mdir_h = METRICS_DIR / f"otp-healthy-{cand}"
        env_h = {"METRICS_DIR": str(mdir_h), "RATE_FAIL_MODE": "open"}
        with run_server(cand, "otp", env=env_h) as base:
            responses = asyncio.run(_timed(base, [spec], timeout=10))
        rows.append(
            {
                "scenario": "otp_healthy_reference",
                "candidate": cand,
                "mode": "otp",
                "fail_mode": "open (per-rule fail_closed)",
                "workers": 1,
                "provider_calls": _provider_calls(mdir_h),
                **_outcomes(responses),
            }
        )
    return rows


def scenario_timeout_pause() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        for cand in CANDIDATES:
            labels = [
                ("open", {"RATE_FAIL_MODE": "open"}),
                ("closed", {"RATE_FAIL_MODE": "closed"}),
            ]
            if cand == "slowapi":
                labels = [
                    ("default (swallow_errors=0)", {"RATE_FAIL_MODE": "open"}),
                    ("swallow_errors=1", {"SLOWAPI_SWALLOW_ERRORS": "1"}),
                ]
            for label, extra in labels:
                with run_server(cand, "ip", env=PAUSE_ENV | extra) as base:
                    warm = asyncio.run(_timed(base, [product("10.81.0.1")], timeout=5))
                    _docker("pause", "bench-redis")
                    try:
                        resps = asyncio.run(
                            _timed(base, [product("10.81.0.2")], timeout=10)
                        )
                    finally:
                        _docker("unpause", "bench-redis")
                    _redis_up()
                rows.append(
                    {
                        "scenario": "redis_paused_timeout",
                        "candidate": cand,
                        "mode": "ip",
                        "fail_mode": label,
                        "workers": 1,
                        "warmup_status": warm[0]["status"],
                        **_outcomes(resps),
                    }
                )
            # OTP route also fails closed on a timed-out Redis call.
            mdir = METRICS_DIR / f"otp-pause-{cand}"
            with run_server(
                cand,
                "otp",
                env=PAUSE_ENV
                | {"RATE_FAIL_MODE": "open", "METRICS_DIR": str(mdir)},
            ) as base:
                spec = (
                    "POST",
                    "/otp/request?phone=%2B15550000079",
                    {"X-Forwarded-For": "10.81.1.1", **auth_headers(1)},
                    None,
                )
                warm = asyncio.run(_timed(base, [spec], timeout=5))
                _flush()
                _docker("pause", "bench-redis")
                try:
                    resps = asyncio.run(_timed(base, [spec], timeout=10))
                finally:
                    _docker("unpause", "bench-redis")
                _redis_up()
            rows.append(
                {
                    "scenario": "otp_paused_timeout_fail_closed",
                    "candidate": cand,
                    "mode": "otp",
                    "fail_mode": "open (per-rule fail_closed)",
                    "workers": 1,
                    "provider_calls": _provider_calls(mdir) - int(warm[0]["status"] == 200),
                    "warmup_status": warm[0]["status"],
                    **_outcomes(resps),
                }
            )
    finally:
        _docker("unpause", "bench-redis", check=False)
        _redis_up()
    return rows


def scenario_outage_traffic_recovery(
    cand: str, workers: int, fail_mode: str = "open", label: str | None = None
) -> dict[str, Any]:
    """Redis stopped during traffic, restarted, app must reconnect and stay exact."""
    label = label or fail_mode
    with run_server(
        cand, "ip", workers=workers, env=OUTAGE_ENV | {"RATE_FAIL_MODE": fail_mode}
    ) as base:
        # warm the app + pool
        warm = asyncio.run(_timed(base, [product("10.82.0.1")], timeout=5))
        assert warm[0]["status"] == 200, (cand, warm)
        _flush()
        try:
            _docker("stop", "-t", "1", "bench-redis")
            # traffic during outage: 12 concurrent distinct IPs
            during = asyncio.run(
                _timed(
                    base,
                    [product(f"10.82.1.{i + 1}") for i in range(12)],
                    timeout=10,
                )
            )
            t0 = time.perf_counter()
            _docker("start", "bench-redis")
            redis_up_ms = _redis_up()
            # app recovery: until a fresh IP request creates its Redis limiter key
            app_recovered_ms: float | None = None
            probe_status = 0
            probe_idx = 0
            while time.perf_counter() - t0 < 25.0:
                probe_idx += 1
                status, has_key = _key_probe(base, f"10.82.2.{probe_idx}")
                probe_status = status
                if has_key and status in (200, 429):
                    app_recovered_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    break
                time.sleep(0.1)
            _flush()
            burst = asyncio.run(aburst(base, [product("10.82.3.1")] * 305))
        except Exception:
            _docker("start", "bench-redis", check=False)
            _redis_up()
            raise
    return {
        "scenario": f"redis_outage_during_traffic_{label}_w{workers}",
        "candidate": cand,
        "mode": "ip",
        "fail_mode": label,
        "workers": workers,
        **_outcomes(during),
        "redis_up_ms": round(redis_up_ms, 2),
        "app_recovered_ms": app_recovered_ms,
        "probe_status_after_recovery": probe_status,
        "quota_burst_after_recovery": {
            "2xx": burst.count(200),
            "429": burst.count(429),
            "other": sorted({c for c in burst if c not in (200, 429)}),
        },
    }


def scenario_pool_exhaustion() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fail_mode in ("open", "closed"):
        env = {
            "REDIS_MAX_CONNECTIONS": "5",
            "RATE_FAIL_MODE": fail_mode,
            "DB_POOL_SIZE": "60",
            "DB_MAX_OVERFLOW": "20",
        }
        for cand in ("redis_sdk", "limits_direct"):
            with run_server(cand, "ip", env=env) as base:
                first = asyncio.run(
                    _timed(base, [product("10.83.0.1")] * 60, timeout=30)
                )
                second = asyncio.run(
                    _timed(base, [product("10.83.0.1")] * 305, timeout=30)
                )
            first_codes = [int(r["status"]) for r in first]
            second_codes = [int(r["status"]) for r in second]
            ok_total = sum(1 for c in first_codes + second_codes if 200 <= c < 300)
            rows.append(
                {
                    "scenario": f"redis_pool_exhaustion_fail_{fail_mode}",
                    "candidate": cand,
                    "mode": "ip",
                    "fail_mode": fail_mode,
                    "workers": 1,
                    "pool_max_connections": 5,
                    "first_burst": _counts(first_codes),
                    "second_burst": _counts(second_codes),
                    **_outcomes(second),
                    "accepted_total": ok_total,
                    "expected_accepted_with_exact_quota": 300,
                    "overshoot": ok_total - 300,
                }
            )
    # OTP rules fail closed even when the shared pool is tiny.
    env = {
        "REDIS_MAX_CONNECTIONS": "5",
        "RATE_FAIL_MODE": "open",
        "DB_POOL_SIZE": "60",
        "DB_MAX_OVERFLOW": "20",
    }
    for cand in CANDIDATES:
        mdir = METRICS_DIR / f"otp-pool-{cand}"
        with run_server(cand, "otp", env=env | {"METRICS_DIR": str(mdir)}) as base:
            specs = [
                (
                    "POST",
                    f"/otp/request?phone=%2B1555{4000000 + i}",
                    {"X-Forwarded-For": f"10.84.0.{i + 1}", **auth_headers(i + 1)},
                    None,
                )
                for i in range(30)
            ]
            resps = asyncio.run(_timed(base, specs, timeout=30))
        codes = [int(r["status"]) for r in resps]
        rows.append(
            {
                "scenario": "otp_pool_exhaustion_fail_closed",
                "candidate": cand,
                "mode": "otp",
                "fail_mode": "open (per-rule fail_closed)",
                "workers": 1,
                "pool_max_connections": 5,
                "provider_calls": _provider_calls(mdir),
                **_outcomes(resps),
                "accepted": sum(1 for c in codes if 200 <= c < 300),
                "provider_calls_equal_accepted": _provider_calls(mdir)
                == sum(1 for c in codes if 200 <= c < 300),
            }
        )
    return rows


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "redis_url": REDIS_URL,
        "notes": [
            "RATE_FAIL_MODE selects fail-open/closed for SDK and direct limits.",
            "SlowAPI has no native fail-closed 429; a Redis error propagates as HTTP 500 before the handler.",
            "OTP rules set fail_closed per rule, so fail mode open still rejects on Redis errors.",
        ],
        "rows": [],
    }
    try:
        _redis_up()
        print("unavailable_before_startup ...", flush=True)
        meta["rows"].extend(scenario_unavailable_before_startup())
        print("timeout_pause ...", flush=True)
        meta["rows"].extend(scenario_timeout_pause())
        for workers in (1, 4):
            for cand in CANDIDATES:
                modes = (
                    (("open", "open"), ("closed", "closed"))
                    if cand != "slowapi"
                    else (("open", "default (500 on error)"),)
                )
                for fail_mode, label in modes:
                    print(
                        f"outage_traffic {cand} {label} w{workers} ...", flush=True
                    )
                    meta["rows"].append(
                        scenario_outage_traffic_recovery(cand, workers, fail_mode, label)
                    )
        print("pool_exhaustion ...", flush=True)
        meta["rows"].extend(scenario_pool_exhaustion())
    finally:
        _docker("start", "bench-redis", check=False)
        _docker("unpause", "bench-redis", check=False)
        _flush()
    OUT.write_text(json.dumps(meta, indent=1) + "\n")
    print(f"wrote {OUT} ({len(meta['rows'])} rows)", flush=True)


if __name__ == "__main__":
    main()
