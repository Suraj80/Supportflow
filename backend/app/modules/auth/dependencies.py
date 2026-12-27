import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OrganizationMember, User
from app.db.session import get_db_session
from app.modules.auth.service import decode_access, set_tenant, user_manager

bearer = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    session: AsyncSession
    user: User
    organization_id: uuid.UUID
    role: str


async def get_auth_context(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[AuthContext]:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    identity = decode_access(credentials.credentials)
    if identity is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token")
    user_id, organization_id = identity
    async with session.begin():
        await set_tenant(session, organization_id)
        user = await user_manager(session).user_db.get(user_id)
        if user is None or not user.is_active or user.home_organization_id != organization_id:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token")
        member = await session.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == organization_id,
                OrganizationMember.user_id == user_id,
            )
        )
        if member is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Organization membership required")
        yield AuthContext(session, user, organization_id, member.role)


def require_roles(*roles: str) -> Callable:
    async def dependency(context: Annotated[AuthContext, Depends(get_auth_context)]) -> AuthContext:
        if context.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return context

    return dependency
