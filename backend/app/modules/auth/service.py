import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi_users import BaseUserManager, UUIDIDMixin
from fastapi_users.authentication import JWTStrategy
from fastapi_users.jwt import decode_jwt, generate_jwt
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import RefreshToken, User

ACCESS_TTL_SECONDS = 15 * 60
REFRESH_TTL_SECONDS = 14 * 24 * 60 * 60
ACCESS_AUDIENCE = ["fastapi-users:auth"]
REFRESH_AUDIENCE = ["supportflow:refresh"]


class TransactionalUserDatabase(SQLAlchemyUserDatabase[User, uuid.UUID]):
    """Keep FastAPI Users writes inside the caller's transaction."""

    async def create(self, create_dict: dict[str, Any]) -> User:
        user = self.user_table(**create_dict)
        self.session.add(user)
        await self.session.flush()
        return user

    async def update(self, user: User, update_dict: dict[str, Any]) -> User:
        for key, value in update_dict.items():
            setattr(user, key, value)
        await self.session.flush()
        return user


class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
    pass


def user_manager(session: AsyncSession) -> UserManager:
    return UserManager(TransactionalUserDatabase(session, User))


class AccessStrategy(JWTStrategy[User, uuid.UUID]):
    async def write_token(self, user: User) -> str:
        return generate_jwt(
            {
                "sub": str(user.id),
                "org": str(user.home_organization_id),
                "aud": self.token_audience,
                "type": "access",
            },
            self.encode_key,
            self.lifetime_seconds,
            algorithm=self.algorithm,
        )


def access_strategy() -> AccessStrategy:
    return AccessStrategy(get_settings().jwt_secret, ACCESS_TTL_SECONDS, ACCESS_AUDIENCE)


def decode_access(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    try:
        data = decode_jwt(token, get_settings().jwt_secret, ACCESS_AUDIENCE)
        if data.get("type") != "access":
            return None
        return uuid.UUID(data["sub"]), uuid.UUID(data["org"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None


def decode_refresh(token: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID] | None:
    try:
        data = decode_jwt(token, get_settings().jwt_secret, REFRESH_AUDIENCE)
        if data.get("type") != "refresh":
            return None
        return (
            uuid.UUID(data["sub"]),
            uuid.UUID(data["org"]),
            uuid.UUID(data["jti"]),
            uuid.UUID(data["family"]),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_refresh(session: AsyncSession, user: User, family_id: uuid.UUID | None = None) -> str:
    token_id = uuid.uuid4()
    family_id = family_id or uuid.uuid4()
    token = generate_jwt(
        {
            "sub": str(user.id),
            "org": str(user.home_organization_id),
            "jti": str(token_id),
            "family": str(family_id),
            "aud": REFRESH_AUDIENCE,
            "type": "refresh",
        },
        get_settings().jwt_secret,
        REFRESH_TTL_SECONDS,
    )
    session.add(
        RefreshToken(
            id=token_id,
            organization_id=user.home_organization_id,
            user_id=user.id,
            family_id=family_id,
            token_hash=token_hash(token),
            expires_at=datetime.now(UTC) + timedelta(seconds=REFRESH_TTL_SECONDS),
        )
    )
    return token


async def set_tenant(session: AsyncSession, organization_id: uuid.UUID) -> None:
    await session.execute(
        text("SELECT set_config('app.current_org', :organization_id, true)"),
        {"organization_id": str(organization_id)},
    )


async def lock_refresh_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    """Serialize rotations and family revocation across different token rows."""
    lock_key = int.from_bytes(family_id.bytes[:8], "big", signed=True)
    await session.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})
