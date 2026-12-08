from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from ..deps import DB, Admin, CurrentUser
from ..models import Role, User
from ..schemas import RoleUpdate, UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(db: DB, _: CurrentUser) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)))


@router.patch("/{user_id}/role", response_model=UserOut)
def change_role(user_id: int, payload: RoleUpdate, db: DB, _: Admin) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")

    if user.role == Role.admin and payload.role != Role.admin:
        admins = db.scalar(select(func.count(User.id)).where(User.role == Role.admin))
        if admins <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "Cannot remove the last admin")

    user.role = payload.role
    db.commit()
    db.refresh(user)
    return user
