from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest
import redis

ROOT = Path(__file__).resolve().parents[1]
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench"
)
SECRET = "benchmark-secret-do-not-use-in-prod"
CANDIDATES = ("redis_sdk", "slowapi", "limits_direct")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def redis_client() -> redis.Redis:
    return redis.Redis.from_url(REDIS_URL, socket_timeout=5, socket_connect_timeout=5)


def auth_headers(
    user_id: int,
    ip: str | None = None,
    *,
    tenant_id: int | None = None,
    account_id: int | None = None,
    api_key_id: int | None = None,
    **extra: str,
) -> dict[str, str]:
    from app.common.auth import make_token

    token = make_token(
        user_id,
        tenant_id=tenant_id,
        account_id=account_id,
        api_key_id=api_key_id,
    )
    h = {"Authorization": f"Bearer {token}"}
    if ip:
        h["X-Forwarded-For"] = ip
    h.update(extra)
    return h


def product(ip: str, user: int | None = None):
    headers = {"X-Forwarded-For": ip}
    if user is not None:
        headers.update(auth_headers(user))
    return ("GET", "/products?page_size=1", headers, None)


@contextmanager
def run_server(
    candidate: str,
    mode: str,
    *,
    workers: int = 1,
    env: dict[str, str] | None = None,
    forwarded_allow_ips: str = "127.0.0.1",
    extra_args: list[str] | None = None,
) -> Iterator[str]:
    port = free_port()
    full_env = os.environ.copy()
    full_env.update(
        {
            "PYTHONPATH": str(ROOT),
            "CANDIDATE": candidate,
            "RATE_MODE": mode,
            "RATE_FAIL_MODE": "open",
            "REDIS_URL": REDIS_URL,
            "DATABASE_URL": DATABASE_URL,
            "AUTH_SECRET": SECRET,
            "REDIS_MAX_CONNECTIONS": "500",
            "REDIS_SOCKET_TIMEOUT": "5.0",
            "REDIS_SOCKET_CONNECT_TIMEOUT": "5.0",
        }
    )
    if env:
        full_env.update(env)
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
        "--proxy-headers",
        "--forwarded-allow-ips",
        forwarded_allow_ips,
        "--workers",
        str(workers),
    ]
    if extra_args:
        cmd.extend(extra_args)
    # a pipe would block the app once the stderr buffer fills with tracebacks
    log = tempfile.NamedTemporaryFile(
        prefix=f"bench-{candidate}-{mode}-", suffix=".log", delete=False
    )
    proc = subprocess.Popen(
        cmd,
        cwd=ROOT,
        env=full_env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    log.close()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 25
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            httpx.get(f"{base}/products?page_size=1", timeout=2.0)
            ready = True
            break
        except httpx.HTTPError:
            time.sleep(0.15)
    if not ready:
        proc.kill()
        proc.wait()
        out = Path(log.name).read_text()
        raise RuntimeError(f"uvicorn {candidate}/{mode} did not start:\n{out}")
    # drop any counters created by the readiness probe so each test starts empty
    try:
        r = redis_client()
        r.flushdb()
        r.close()
    except Exception:
        pass
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        out = Path(log.name).read_text()
        if "Traceback" in out or "ERROR" in out:
            print(f"--- server output {candidate}/{mode} ---\n{out[-1500:]}")
        Path(log.name).unlink(missing_ok=True)


async def aburst(
    base: str,
    specs: list[tuple[str, str, dict[str, str], Any]],
    *,
    headers: dict[str, str] | None = None,
) -> list[int]:
    """Fire specs concurrently: each spec is (method, path, headers, json_body)."""
    limits = httpx.Limits(max_connections=400, max_keepalive_connections=400)
    async with httpx.AsyncClient(base_url=base, timeout=60.0, limits=limits) as client:
        async def one(spec: tuple[str, str, dict[str, str], Any]) -> int:
            method, path, hdrs, body = spec
            r = await client.request(
                method, path, headers={**(headers or {}), **hdrs}, json=body
            )
            return r.status_code

        return await asyncio.gather(*(one(s) for s in specs))


async def aseq(
    base: str,
    specs: list[tuple[str, str, dict[str, str], Any]],
    *,
    headers: dict[str, str] | None = None,
) -> list[int]:
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=20)
    async with httpx.AsyncClient(base_url=base, timeout=30.0, limits=limits) as client:
        out = []
        for method, path, hdrs, body in specs:
            r = await client.request(
                method, path, headers={**(headers or {}), **hdrs}, json=body
            )
            out.append(r.status_code)
        return out


@pytest.fixture(autouse=True)
def clean_redis():
    r = redis_client()
    r.flushdb()
    yield
    r.flushdb()
    r.close()


@pytest.fixture(scope="session")
def tokens() -> list[dict[str, Any]]:
    return json.loads((ROOT / "k6" / "data" / "users.json").read_text())


def assert_statuses(codes: list[int], expected_2xx: int, expected_429: int) -> None:
    ok = sum(1 for c in codes if 200 <= c < 300)
    limited = sum(1 for c in codes if c == 429)
    other = sorted({c for c in codes if not (200 <= c < 300) and c != 429})
    assert (ok, limited, other) == (expected_2xx, expected_429, []), (
        f"2xx={ok} 429={limited} other={other}"
    )
