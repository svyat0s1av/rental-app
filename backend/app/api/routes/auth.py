from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    HTTPException,
    Request,
    Response
)
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.user import UserCreate, UserResponse
from app.crud.user import get_user_by_email, create_user
from app.core.config import settings
from app.core.security import (
    verify_password,
    create_access_token
)
from app.crud.refresh_token import (
    create_refresh_token,
    rotate_refresh_token,
    revoke_refresh_token
)


router = APIRouter()


def check_origin(request: Request):
    origin = request.headers.get("origin")

    if (
        origin is not None
        and origin not in settings.cors_origins
        and origin != f"{request.url.scheme}://{request.url.netloc}"
    ):
        raise HTTPException(
            status_code=403,
            detail="Недопустимый источник запроса"
        )


def token_response(
    response: Response,
    user_id: int,
    refresh_token: str,
    expires_at: datetime
):
    access_token = create_access_token({
        "sub": str(user_id)
    })

    max_age = max(
        0,
        int(
            (expires_at - datetime.now(timezone.utc))
            .total_seconds()
        )
    )

    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict",
        max_age=max_age,
        path="/api/auth"
    )

    response.headers["Cache-Control"] = "no-store"

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


@router.post("/register", response_model=UserResponse)
async def register(
    user_in: UserCreate,
    db: AsyncSession = Depends(get_db)
):
    existing_user = await get_user_by_email(
        db,
        email=user_in.email
    )

    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="Пользователь с таким email уже существует"
        )

    return await create_user(db, user_in)


@router.post("/login", dependencies=[Depends(check_origin)])
async def login(
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
    refresh_token: str | None = Cookie(default=None)
):
    user = await get_user_by_email(
        db,
        email=form_data.username
    )

    if not user or not verify_password(
        form_data.password,
        user.hashed_password
    ):
        raise HTTPException(
            status_code=400,
            detail="Неверный email или пароль"
        )

    if refresh_token:
        await revoke_refresh_token(db, refresh_token)

    token, expires_at = await create_refresh_token(
        db,
        user.id
    )

    return token_response(
        response,
        user.id,
        token,
        expires_at
    )


@router.post("/refresh", dependencies=[Depends(check_origin)])
async def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db)
):
    if not refresh_token:
        raise HTTPException(
            status_code=401,
            detail="Refresh token отсутствует"
        )

    result = await rotate_refresh_token(
        db,
        refresh_token
    )

    if result is None:
        raise HTTPException(
            status_code=401,
            detail="Сессия истекла. Войдите снова"
        )

    user_id, new_token, expires_at = result

    return token_response(
        response,
        user_id,
        new_token,
        expires_at
    )


@router.post(
    "/logout",
    status_code=204,
    dependencies=[Depends(check_origin)]
)
async def logout(
    refresh_token: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db)
):
    if refresh_token:
        await revoke_refresh_token(db, refresh_token)

    response = Response(status_code=204)

    response.delete_cookie(
        key="refresh_token",
        path="/api/auth",
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict"
    )

    response.headers["Cache-Control"] = "no-store"

    return response