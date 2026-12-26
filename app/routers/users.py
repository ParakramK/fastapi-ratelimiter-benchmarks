from fastapi import Depends, HTTPException, Request, Response

from app.common.auth import get_current_user
from app.common.database import SessionLocal
from app.common.models import User
from app.common.schemas import UserOut


async def get_me(
    request: Request, response: Response, user_id: int = Depends(get_current_user)
) -> UserOut:
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return UserOut.model_validate(user)
