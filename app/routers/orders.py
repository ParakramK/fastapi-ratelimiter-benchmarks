from decimal import Decimal

from datetime import datetime, timezone
from fastapi import Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.common.auth import get_current_user
from app.common.database import SessionLocal
from app.common.models import Order, OrderItem, Product
from app.common.schemas import (
    OrderCreate,
    OrderItemOut,
    OrderOut,
    OrderStatus,
    Page,
)


async def list_orders(
    request: Request,
    response: Response,
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(20, ge=1, le=100),
    status: OrderStatus | None = Query(None),
    user_id: int = Depends(get_current_user),
) -> Page[OrderOut]:
    conds = [Order.user_id == user_id]
    if status is not None:
        conds.append(Order.status == status)

    async with SessionLocal() as session:
        total = (
            await session.execute(select(func.count()).select_from(Order).where(*conds))
        ).scalar_one()
        rows = (
            await session.scalars(
                select(Order)
                .where(*conds)
                .options(selectinload(Order.items))
                .order_by(Order.created_at.desc(), Order.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        ).all()
    return Page[OrderOut](
        items=[OrderOut.model_validate(o) for o in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


async def create_order(
    request: Request,
    body: OrderCreate,
    response: Response,
    user_id: int = Depends(get_current_user),
) -> OrderOut:
    product_ids = {item.product_id for item in body.items}
    created_at = datetime.now(timezone.utc)
    async with SessionLocal() as session:
        async with session.begin():
            products = {
                p.id: p
                for p in (
                    await session.scalars(select(Product).where(Product.id.in_(product_ids)))
                ).all()
            }
            missing = sorted(
                pid for pid in product_ids if pid not in products or products[pid].status != "active"
            )
            if missing:
                raise HTTPException(status_code=422, detail=f"Unknown or inactive products: {missing}")
            total = Decimal("0.00")
            items: list[OrderItem] = []
            for line in body.items:
                price = products[line.product_id].price
                total += price * line.quantity
                items.append(
                    OrderItem(
                        product_id=line.product_id,
                        quantity=line.quantity,
                        unit_price=price,
                    )
                )
            order = Order(
                user_id=user_id,
                status="pending",
                total=total,
                created_at=created_at,
                items=items,
            )
            session.add(order)
            await session.flush()
            order_id = order.id
            item_out = [
                OrderItemOut(
                    id=it.id, product_id=it.product_id, quantity=it.quantity, unit_price=it.unit_price
                )
                for it in items
            ]
    response.status_code = 201
    return OrderOut(
        id=order_id,
        user_id=user_id,
        status="pending",
        total=total,
        created_at=created_at,
        items=item_out,
    )
