from decimal import Decimal

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import case, func, select

from app.common.auth import get_current_user
from app.common.database import SessionLocal
from app.common.models import Order, OrderItem, Product, User
from app.common.schemas import DashboardOut, OrderSummary, TopProduct


async def get_dashboard(
    request: Request, response: Response, user_id: int = Depends(get_current_user)
) -> DashboardOut:
    open_states = ("pending", "paid", "shipped")
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")

        agg = (
            await session.execute(
                select(
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.total), 0),
                    func.count(case((Order.status.in_(open_states), 1))),
                ).where(Order.user_id == user_id)
            )
        ).one()
        order_count, total_spent, open_count = int(agg[0]), Decimal(agg[1]), int(agg[2])

        breakdown_rows = (
            await session.execute(
                select(Order.status, func.count(Order.id))
                .where(Order.user_id == user_id)
                .group_by(Order.status)
            )
        ).all()
        breakdown = {status: int(count) for status, count in breakdown_rows}

        recent = (
            await session.scalars(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.created_at.desc(), Order.id.desc())
                .limit(5)
            )
        ).all()

        top_rows = (
            await session.execute(
                select(
                    Product.name,
                    func.sum(OrderItem.quantity),
                    func.sum(OrderItem.quantity * OrderItem.unit_price),
                )
                .join(Order, Order.id == OrderItem.order_id)
                .join(Product, Product.id == OrderItem.product_id)
                .where(Order.user_id == user_id)
                .group_by(Product.name)
                .order_by(func.sum(OrderItem.quantity).desc())
                .limit(5)
            )
        ).all()

    avg = (total_spent / order_count) if order_count else Decimal("0.00")
    tier = "gold" if total_spent >= 5000 else "silver" if total_spent >= 1000 else "bronze"
    return DashboardOut(
        user_id=user_id,
        email=user.email,
        order_count=order_count,
        open_order_count=open_count,
        total_spent=total_spent,
        average_order_value=avg.quantize(Decimal("0.01")),
        loyalty_tier=tier,
        status_breakdown=breakdown,
        recent_orders=[OrderSummary.model_validate(o) for o in recent],
        top_products=[
            TopProduct(name=name, units=int(units), revenue=Decimal(revenue))
            for name, units, revenue in top_rows
        ],
    )
