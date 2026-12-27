import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from fastapi_users.jwt import generate_jwt

from app.api.v1.identity import set_refresh_cookie
from app.core.config import get_settings
from app.modules.auth.dependencies import AuthContext, require_roles
from app.modules.auth.service import (
    ACCESS_AUDIENCE,
    REFRESH_AUDIENCE,
    decode_access,
    decode_refresh,
)


def test_access_token_validation() -> None:
    settings = get_settings()
    user_id = uuid.uuid4()
    organization_id = uuid.uuid4()
    payload = {
        "sub": str(user_id),
        "org": str(organization_id),
        "aud": ACCESS_AUDIENCE,
        "type": "access",
    }
    token = generate_jwt(payload, settings.jwt_secret, 60)
    assert decode_access(token) == (user_id, organization_id)
    assert decode_refresh(token) is None
    assert decode_access(token + "tampered") is None
    assert decode_access(generate_jwt(payload, settings.jwt_secret, -1)) is None


def test_refresh_token_validation() -> None:
    settings = get_settings()
    parts = tuple(uuid.uuid4() for _ in range(4))
    token = generate_jwt(
        {
            "sub": str(parts[0]),
            "org": str(parts[1]),
            "jti": str(parts[2]),
            "family": str(parts[3]),
            "aud": REFRESH_AUDIENCE,
            "type": "refresh",
        },
        settings.jwt_secret,
        60,
    )
    assert decode_refresh(token) == parts
    assert decode_access(token) is None


@pytest.mark.asyncio
async def test_role_dependency() -> None:
    dependency = require_roles("org_admin")
    context = AuthContext(None, None, uuid.uuid4(), "reviewer")  # type: ignore[arg-type]
    with pytest.raises(HTTPException) as error:
        await dependency(context)
    assert error.value.status_code == 403
    context.role = "org_admin"
    assert await dependency(context) is context


def test_browser_cookie_is_secure_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.api.v1.identity.get_settings",
        lambda: SimpleNamespace(app_env="production"),
    )
    response = Response()
    set_refresh_cookie(response, "opaque-refresh-token")
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Secure" in cookie
    assert "Max-Age=1209600" in cookie
