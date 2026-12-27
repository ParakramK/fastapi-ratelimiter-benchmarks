"""Shared route table; candidates only supply dependencies or wrappers."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends
from fastapi.routing import APIRoute

from app.common.auth import get_optional_user
from app.routers.dashboard import get_dashboard
from app.routers.orders import create_order, list_orders
from app.routers.otp import request_otp
from app.routers.products import list_products
from app.routers.users import get_me

Handler = Callable[..., object]
# (route key, HTTP method, path, handler)
ROUTES: tuple[tuple[str, str, str, Handler], ...] = (
    ("GET /products", "GET", "/products", list_products),
    ("GET /users/me", "GET", "/users/me", get_me),
    ("GET /orders", "GET", "/orders", list_orders),
    ("POST /orders", "POST", "/orders", create_order),
    ("GET /dashboard", "GET", "/dashboard", get_dashboard),
    ("POST /otp/request", "POST", "/otp/request", request_otp),
)
ROUTE_KEYS: list[str] = [r[0] for r in ROUTES]


def build_router(
    *,
    dependencies: Callable[[str], list[Depends]] | None = None,
    wrap: Callable[[str, Handler], Handler] | None = None,
) -> APIRouter:
    router = APIRouter()
    for key, method, path, handler in ROUTES:
        deps = [Depends(get_optional_user)]
        if dependencies is not None:
            deps.extend(dependencies(key))
        endpoint = wrap(key, handler) if wrap is not None else handler
        route = APIRoute(
            path,
            endpoint,
            methods=[method],
            dependencies=deps,
            status_code=201 if key == "POST /orders" else 200,
        )
        router.routes.append(route)
    return router
