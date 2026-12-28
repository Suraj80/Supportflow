import hmac
import uuid
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi_users import exceptions as user_exceptions
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Organization, OrganizationMember, RefreshToken
from app.db.session import get_db_session
from app.modules.auth.dependencies import AuthContext, get_auth_context
from app.modules.auth.schemas import (
    BrowserAccessToken,
    LoginRequest,
    OrganizationMe,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    TokenPair,
    UserCreate,
)
from app.modules.auth.service import (
    REFRESH_TTL_SECONDS,
    access_strategy,
    decode_refresh,
    issue_refresh,
    lock_refresh_family,
    set_tenant,
    token_hash,
    user_manager,
)

router = APIRouter()
REFRESH_COOKIE = "supportflow_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth/browser"


def require_browser_origin(request: Request) -> None:
    settings = get_settings()
    allowed_origins = {settings.browser_origin}
    if settings.app_env == "development":
        configured = urlsplit(settings.browser_origin)
        if configured.hostname in {"127.0.0.1", "localhost"}:
            alternate_host = "localhost" if configured.hostname == "127.0.0.1" else "127.0.0.1"
            port = f":{configured.port}" if configured.port is not None else ""
            allowed_origins.add(f"{configured.scheme}://{alternate_host}{port}")
    if request.headers.get("origin") not in allowed_origins:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Browser origin not allowed")


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=REFRESH_TTL_SECONDS,
        path=REFRESH_COOKIE_PATH,
        secure=get_settings().app_env != "development",
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        secure=get_settings().app_env != "development",
        httponly=True,
        samesite="strict",
    )


@router.post("/auth/register", response_model=RegisterResponse, status_code=201, tags=["auth"])
async def register(
    body: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> RegisterResponse:
    organization_id = uuid.uuid4()
    try:
        async with session.begin():
            await set_tenant(session, organization_id)
            organization = Organization(
                id=organization_id,
                name=body.organization_name.strip(),
                public_chat_slug=f"org-{organization_id.hex}",
            )
            session.add(organization)
            await session.flush()
            manager = user_manager(session)
            user = await manager.create(
                UserCreate(
                    email=str(body.email).lower(),
                    password=body.password,
                    home_organization_id=organization_id,
                ),
                safe=True,
            )
            session.add(
                OrganizationMember(
                    organization_id=organization_id, user_id=user.id, role="org_admin"
                )
            )
        return RegisterResponse(user_id=user.id, organization_id=organization_id)
    except (user_exceptions.UserAlreadyExists, IntegrityError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Account already exists") from exc


async def login_tokens(
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenPair:
    async with session.begin():
        manager = user_manager(session)
        user = await manager.authenticate(
            OAuth2PasswordRequestForm(username=str(body.email), password=body.password)
        )
        if user is None or not user.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
        await set_tenant(session, user.home_organization_id)
        member = await session.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == user.home_organization_id,
                OrganizationMember.user_id == user.id,
            )
        )
        if member is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Organization membership required")
        access_token = await access_strategy().write_token(user)
        refresh_token = issue_refresh(session, user)
    return TokenPair(access_token=access_token, refresh_token=refresh_token)


@router.post("/auth/login", response_model=TokenPair, tags=["auth"])
async def login(
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenPair:
    return await login_tokens(body, session)


async def rotate_tokens(
    refresh_token: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenPair:
    identity = decode_refresh(refresh_token)
    if identity is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    user_id, organization_id, token_id, family_id = identity
    replayed = False
    result = None
    async with session.begin():
        await set_tenant(session, organization_id)
        await lock_refresh_family(session, family_id)
        record = await session.scalar(
            select(RefreshToken)
            .where(
                RefreshToken.id == token_id,
                RefreshToken.organization_id == organization_id,
                RefreshToken.user_id == user_id,
                RefreshToken.family_id == family_id,
            )
            .with_for_update()
        )
        if record is None or not hmac.compare_digest(record.token_hash, token_hash(refresh_token)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
        if record.consumed_at is not None:
            replayed = True
            await session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.organization_id == organization_id,
                    RefreshToken.family_id == family_id,
                )
                .values(revoked_at=datetime.now(UTC))
            )
        elif record.revoked_at is not None or record.expires_at <= datetime.now(UTC):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
        else:
            user = await user_manager(session).user_db.get(user_id)
            if user is None or not user.is_active or user.home_organization_id != organization_id:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
            member = await session.scalar(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == organization_id,
                    OrganizationMember.user_id == user_id,
                )
            )
            if member is None:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Organization membership required")
            record.consumed_at = datetime.now(UTC)
            access_token = await access_strategy().write_token(user)
            refresh_token = issue_refresh(session, user, family_id)
            result = TokenPair(access_token=access_token, refresh_token=refresh_token)
    if replayed or result is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token was already used")
    return result


@router.post("/auth/refresh", response_model=TokenPair, tags=["auth"])
async def refresh(
    body: RefreshRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenPair:
    return await rotate_tokens(body.refresh_token, session)


async def revoke_token(
    refresh_token: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    identity = decode_refresh(refresh_token)
    if identity is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    user_id, organization_id, token_id, family_id = identity
    async with session.begin():
        await set_tenant(session, organization_id)
        await lock_refresh_family(session, family_id)
        record = await session.scalar(
            select(RefreshToken).where(
                RefreshToken.id == token_id,
                RefreshToken.organization_id == organization_id,
                RefreshToken.user_id == user_id,
                RefreshToken.family_id == family_id,
            )
        )
        if record is None or not hmac.compare_digest(record.token_hash, token_hash(refresh_token)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.organization_id == organization_id,
                RefreshToken.family_id == family_id,
            )
            .values(revoked_at=datetime.now(UTC))
        )


@router.post("/auth/logout", status_code=204, tags=["auth"])
async def logout(
    body: RefreshRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await revoke_token(body.refresh_token, session)


@router.post("/auth/browser/login", response_model=BrowserAccessToken, tags=["auth"])
async def browser_login(
    request: Request,
    response: Response,
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> BrowserAccessToken:
    require_browser_origin(request)
    tokens = await login_tokens(body, session)
    set_refresh_cookie(response, tokens.refresh_token)
    return BrowserAccessToken(access_token=tokens.access_token)


@router.post("/auth/browser/refresh", response_model=BrowserAccessToken, tags=["auth"])
async def browser_refresh(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> BrowserAccessToken | Response:
    require_browser_origin(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    try:
        tokens = await rotate_tokens(token, session)
    except HTTPException as exc:
        rejected = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        clear_refresh_cookie(rejected)
        return rejected
    set_refresh_cookie(response, tokens.refresh_token)
    return BrowserAccessToken(access_token=tokens.access_token)


@router.post("/auth/browser/logout", status_code=204, tags=["auth"])
async def browser_logout(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    require_browser_origin(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if token is not None:
        try:
            await revoke_token(token, session)
        except HTTPException:
            pass
    clear_refresh_cookie(response)


@router.get("/organizations/me", response_model=OrganizationMe, tags=["organizations"])
async def organization_me(
    context: Annotated[AuthContext, Depends(get_auth_context)],
) -> OrganizationMe:
    organization = await context.session.get(Organization, context.organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Organization unavailable")
    return OrganizationMe(
        id=organization.id,
        name=organization.name,
        role=context.role,
        public_chat_slug=organization.public_chat_slug,
    )
