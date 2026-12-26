"""Plain FastAPI with no rate limiting (Scenario A)."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI

from app.routers import build_router


def apply(app: FastAPI) -> APIRouter:
    return build_router()
