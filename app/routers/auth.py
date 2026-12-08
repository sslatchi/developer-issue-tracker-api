from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, or_, select

from ..config import settings
from ..deps import DB, CurrentUser
from ..models import Role, User
from ..schemas import LoginRequest, Token, UserCreate, UserOut
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_token(user: User) -> Token:
    return Token(
        access_token=create_access_token(user.id, user.role.value),
        expires_in=settings.access_token_expire_minutes * 60,
        role=user.role,
    )


def _authenticate(db: DB, email: str, password: str) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if user is None or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: DB) -> User:
    clash = db.scalar(
        select(User).where(
            or_(
                func.lower(User.email) == payload.email.lower(),
                func.lower(User.username) == payload.username.lower(),
            )
        )
    )
    if clash:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email or username is already registered")

    # The first account on a fresh install becomes the admin.
    is_first = db.scalar(select(func.count(User.id))) == 0
    user = User(
        email=payload.email.lower(),
        username=payload.username,
        hashed_password=hash_password(payload.password),
        role=Role.admin if is_first else Role.member,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(payload: LoginRequest, db: DB) -> Token:
    return _issue_token(_authenticate(db, payload.email, payload.password))


@router.post("/token", response_model=Token, include_in_schema=True)
def login_form(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DB) -> Token:
    """OAuth2 password flow, used by the Authorize button in /docs. Username is the email."""
    return _issue_token(_authenticate(db, form.username, form.password))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user
