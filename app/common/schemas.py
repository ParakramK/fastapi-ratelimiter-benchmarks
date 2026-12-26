"""Pydantic v2 request/response models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    status: str
    created_at: datetime


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    price: Decimal
    status: str
    created_at: datetime


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity: int
    unit_price: Decimal


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    status: str
    total: Decimal
    created_at: datetime
    items: list[OrderItemOut]


class OrderItemCreate(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=20)


class OrderCreate(BaseModel):
    items: list[OrderItemCreate] = Field(min_length=1, max_length=10)


class OrderSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    total: Decimal
    created_at: datetime


class TopProduct(BaseModel):
    name: str
    units: int
    revenue: Decimal


class DashboardOut(BaseModel):
    user_id: int
    email: str
    order_count: int
    open_order_count: int
    total_spent: Decimal
    average_order_value: Decimal
    loyalty_tier: Literal["bronze", "silver", "gold"]
    status_breakdown: dict[str, int]
    recent_orders: list[OrderSummary]
    top_products: list[TopProduct]


ProductStatus = Literal["active", "draft", "archived"]
OrderStatus = Literal["pending", "paid", "shipped", "completed", "cancelled"]
