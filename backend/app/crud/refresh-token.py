from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.refresh_token import RefreshToken


def hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


async def create_refresh_token(
    db: AsyncSession,
    user_id: int
):
    token = token_urlsafe(32)

    now = datetime.now(timezone.utc)

    expires_at = now + timedelta(
        days=settings.refresh_token_expire_days
    )

    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.expires_at <= now
        )
    )

    db_token = RefreshToken(
        user_id=user_id,
        token_hash=hash_token(token),
        expires_at=expires_at
    )

    db.add(db_token)
    await db.commit()

    return token, expires_at


async def rotate_refresh_token(
    db: AsyncSession,
    token: str
):
    new_token = token_urlsafe(32)

    result = await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.token_hash == hash_token(token),
            RefreshToken.expires_at > datetime.now(timezone.utc)
        )
        .values(
            token_hash=hash_token(new_token)
        )
        .returning(
            RefreshToken.user_id,
            RefreshToken.expires_at
        )
    )

    row = result.one_or_none()

    await db.commit()

    if row is None:
        return None

    return row.user_id, new_token, row.expires_at


async def revoke_refresh_token(
    db: AsyncSession,
    token: str
):
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.token_hash == hash_token(token)
        )
    )

    await db.commit()