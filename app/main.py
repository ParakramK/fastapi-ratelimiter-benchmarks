"""Application entry point: one shared app, candidate selected by environment."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from app.common.database import engine
from app.common.instrumentation import _Sampler, start_sampler
from app.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    sampler: _Sampler | None = start_sampler(
        engine, get_settings().metrics_dir or "", app
    )
    try:
        yield
    finally:
        if sampler is not None:
            await sampler.stop()
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="FastAPI rate-limit benchmark", lifespan=lifespan)

    if settings.candidate == "baseline":
        from app.candidates.baseline import apply

        app.include_router(apply(app))
    elif settings.candidate == "redis_sdk":
        from app.candidates.redis_sdk import apply

        app.include_router(apply(app))
    elif settings.candidate == "slowapi":
        from app.candidates.slowapi import apply

        app.include_router(apply(app))
    elif settings.candidate == "limits_direct":
        from app.candidates.limits_direct import apply

        app.include_router(apply(app))
    else:  # validated in Settings
        raise ValueError(settings.candidate)
    return app


app = create_app()
