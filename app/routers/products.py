from decimal import Decimal

from fastapi import Query, Request, Response
from sqlalchemy import func, select

from app.common.database import SessionLocal
from app.common.models import Product
from app.common.schemas import Page, ProductOut, ProductStatus


async def list_products(
    request: Request,
    response: Response,
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(20, ge=1, le=100),
    status: ProductStatus = Query("active"),
    q: str | None = Query(None, min_length=1, max_length=100),
    min_price: Decimal | None = Query(None, ge=0),
    max_price: Decimal | None = Query(None, ge=0),
) -> Page[ProductOut]:
    conds = [Product.status == status]
    if q:
        conds.append(Product.name.ilike(f"%{q}%"))
    if min_price is not None:
        conds.append(Product.price >= min_price)
    if max_price is not None:
        conds.append(Product.price <= max_price)

    async with SessionLocal() as session:
        total = (
            await session.execute(select(func.count()).select_from(Product).where(*conds))
        ).scalar_one()
        rows = (
            await session.scalars(
                select(Product)
                .where(*conds)
                .order_by(Product.id)
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        ).all()
    return Page[ProductOut](
        items=[ProductOut.model_validate(p) for p in rows],
        page=page,
        page_size=page_size,
        total=total,
    )
