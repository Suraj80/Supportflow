import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db.session import engine as app_engine
from app.main import app


@pytest.mark.asyncio
async def test_identity_and_tenant_isolation() -> None:
    settings = get_settings()
    owner_engine = create_async_engine(settings.database_url)
    created: list[tuple[str, str]] = []
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/api/v1/organizations/me")).status_code == 401

            organizations = []
            for label in ("a", "b"):
                email = f"test-{uuid.uuid4()}@example.com"
                password = "correct horse battery staple"
                registered = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email,
                        "password": password,
                        "organization_name": f"Tenant {label}",
                    },
                )
                assert registered.status_code == 201, registered.text
                created.append((registered.json()["user_id"], registered.json()["organization_id"]))
                logged_in = await client.post(
                    "/api/v1/auth/login", json={"email": email, "password": password}
                )
                assert logged_in.status_code == 200, logged_in.text
                organizations.append((registered.json(), logged_in.json()))

            a, a_tokens = organizations[0]
            b, b_tokens = organizations[1]
            duplicate = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "password": password,
                    "organization_name": "Duplicate",
                },
            )
            assert duplicate.status_code == 409
            async with owner_engine.begin() as connection:
                assert (
                    await connection.scalar(
                        text("SELECT count(*) FROM organizations WHERE name = 'Duplicate'")
                    )
                ) == 0
            a_headers = {"Authorization": f"Bearer {a_tokens['access_token']}"}
            b_headers = {"Authorization": f"Bearer {b_tokens['access_token']}"}
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": "wrong-password"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/api/v1/organizations/me",
                    headers={"Authorization": "Bearer invalid-token"},
                )
            ).status_code == 401
            a_me = await client.get("/api/v1/organizations/me", headers=a_headers)
            b_me = await client.get("/api/v1/organizations/me", headers=b_headers)
            assert a_me.status_code == b_me.status_code == 200
            assert a_me.json() == {
                "id": a["organization_id"],
                "name": "Tenant a",
                "role": "org_admin",
                "public_chat_slug": f"org-{uuid.UUID(a['organization_id']).hex}",
            }
            assert b_me.json() == {
                "id": b["organization_id"],
                "name": "Tenant b",
                "role": "org_admin",
                "public_chat_slug": f"org-{uuid.UUID(b['organization_id']).hex}",
            }
            assert (
                await client.get(
                    "/api/v1/organizations/me?organization_id=" + b["organization_id"],
                    headers=a_headers,
                )
            ).json()["id"] == a["organization_id"]

            async with app_engine.begin() as connection:
                role = await connection.execute(
                    text(
                        "SELECT r.rolsuper, r.rolbypassrls FROM pg_roles r "
                        "WHERE r.rolname = current_user"
                    )
                )
                assert role.one() == (False, False)
                policies = (
                    (
                        await connection.execute(
                            text(
                                "SELECT relname FROM pg_class "
                                "WHERE relname IN ('organizations', 'organization_members', "
                                "'refresh_tokens') AND relrowsecurity AND relforcerowsecurity"
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert set(policies) == {
                    "organizations",
                    "organization_members",
                    "refresh_tokens",
                }
                assert (await connection.scalar(text("SELECT count(*) FROM organizations"))) == 0
                assert (
                    await connection.scalar(text("SELECT count(*) FROM organization_members"))
                ) == 0
                assert (await connection.scalar(text("SELECT count(*) FROM refresh_tokens"))) == 0
            async with app_engine.begin() as connection:
                await connection.execute(
                    text("SELECT set_config('app.current_org', :org, true)"),
                    {"org": a["organization_id"]},
                )
                rows = (
                    (await connection.execute(text("SELECT id::text FROM organizations")))
                    .scalars()
                    .all()
                )
                assert rows == [a["organization_id"]]
                members = (
                    (
                        await connection.execute(
                            text("SELECT organization_id::text FROM organization_members")
                        )
                    )
                    .scalars()
                    .all()
                )
                refresh_tokens = (
                    (
                        await connection.execute(
                            text("SELECT organization_id::text FROM refresh_tokens")
                        )
                    )
                    .scalars()
                    .all()
                )
                assert members == refresh_tokens == [a["organization_id"]]
                changed = await connection.execute(
                    text("UPDATE organizations SET name = 'wrong' WHERE id = :id"),
                    {"id": uuid.UUID(b["organization_id"])},
                )
                assert changed.rowcount == 0
            async with app_engine.begin() as connection:
                assert (await connection.scalar(text("SELECT count(*) FROM organizations"))) == 0
            with pytest.raises(DBAPIError, match="row-level security"):
                async with app_engine.begin() as connection:
                    await connection.execute(
                        text("SELECT set_config('app.current_org', :org, true)"),
                        {"org": a["organization_id"]},
                    )
                    await connection.execute(
                        text("INSERT INTO organizations (id, name) VALUES (:id, 'wrong')"),
                        {"id": uuid.uuid4()},
                    )

            async with owner_engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE organization_members SET role = 'reviewer' "
                        "WHERE organization_id = :id"
                    ),
                    {"id": uuid.UUID(a["organization_id"])},
                )
            assert (await client.get("/api/v1/organizations/me", headers=a_headers)).json()[
                "role"
            ] == "reviewer"
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text("UPDATE users SET is_active = false WHERE id = :id"),
                    {"id": uuid.UUID(a["user_id"])},
                )
            assert (
                await client.get("/api/v1/organizations/me", headers=a_headers)
            ).status_code == 401
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text("UPDATE users SET is_active = true WHERE id = :id"),
                    {"id": uuid.UUID(a["user_id"])},
                )
                await connection.execute(
                    text(
                        "DELETE FROM organization_members "
                        "WHERE organization_id = :org AND user_id = :user"
                    ),
                    {
                        "org": uuid.UUID(a["organization_id"]),
                        "user": uuid.UUID(a["user_id"]),
                    },
                )
            assert (
                await client.get("/api/v1/organizations/me", headers=a_headers)
            ).status_code == 403
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO organization_members (organization_id, user_id, role) "
                        "VALUES (:org, :user, 'org_admin')"
                    ),
                    {
                        "org": uuid.UUID(a["organization_id"]),
                        "user": uuid.UUID(a["user_id"]),
                    },
                )

            refreshed = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": a_tokens["refresh_token"]}
            )
            assert refreshed.status_code == 200, refreshed.text
            replay = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": a_tokens["refresh_token"]}
            )
            assert replay.status_code == 401
            assert (
                await client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": refreshed.json()["refresh_token"]},
                )
            ).status_code == 401

            concurrent = await asyncio.gather(
                client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": b_tokens["refresh_token"]}
                ),
                client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": b_tokens["refresh_token"]}
                ),
            )
            assert sorted(response.status_code for response in concurrent) == [200, 401]
            winner = next(response for response in concurrent if response.status_code == 200)
            assert (
                await client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": winner.json()["refresh_token"]},
                )
            ).status_code == 401
            fresh_login = await client.post(
                "/api/v1/auth/login", json={"email": email, "password": password}
            )
            assert fresh_login.status_code == 200
            fresh_refresh_token = fresh_login.json()["refresh_token"]
            logout = await client.post(
                "/api/v1/auth/logout", json={"refresh_token": fresh_refresh_token}
            )
            assert logout.status_code == 204
            assert (
                await client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": fresh_refresh_token}
                )
            ).status_code == 401

            browser_path = "/api/v1/auth/browser"
            browser_origin = {"Origin": settings.browser_origin}
            assert (
                await client.post(
                    f"{browser_path}/login",
                    json={"email": email, "password": password},
                    headers={"Origin": "https://untrusted.example"},
                )
            ).status_code == 403
            browser_login = await client.post(
                f"{browser_path}/login",
                json={"email": email, "password": password},
                headers=browser_origin,
            )
            assert browser_login.status_code == 200, browser_login.text
            assert set(browser_login.json()) == {"access_token", "token_type"}
            cookie_header = browser_login.headers["set-cookie"]
            assert "HttpOnly" in cookie_header
            assert "SameSite=strict" in cookie_header
            assert "Path=/api/v1/auth/browser" in cookie_header
            first_cookie = client.cookies.get("supportflow_refresh")
            assert first_cookie
            assert (
                await client.post(
                    f"{browser_path}/refresh", headers={"Origin": "https://untrusted.example"}
                )
            ).status_code == 403
            browser_refreshed = await client.post(f"{browser_path}/refresh", headers=browser_origin)
            assert browser_refreshed.status_code == 200, browser_refreshed.text
            second_cookie = client.cookies.get("supportflow_refresh")
            assert second_cookie and second_cookie != first_cookie
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as replay_client:
                replay = await replay_client.post(
                    f"{browser_path}/refresh",
                    headers={**browser_origin, "Cookie": f"supportflow_refresh={first_cookie}"},
                )
                assert replay.status_code == 401
                assert "Max-Age=0" in replay.headers["set-cookie"]
            assert (
                await client.post(f"{browser_path}/refresh", headers=browser_origin)
            ).status_code == 401
            browser_login = await client.post(
                f"{browser_path}/login",
                json={"email": email, "password": password},
                headers={"Origin": "http://localhost:5173"},
            )
            assert browser_login.status_code == 200
            assert (
                await client.post(
                    f"{browser_path}/logout", headers={"Origin": "https://untrusted.example"}
                )
            ).status_code == 403
            async with owner_engine.begin() as connection:
                await connection.execute(
                    text(
                        "DELETE FROM organization_members "
                        "WHERE organization_id = :org AND user_id = :user"
                    ),
                    {
                        "org": uuid.UUID(b["organization_id"]),
                        "user": uuid.UUID(b["user_id"]),
                    },
                )
            assert (
                await client.get(
                    "/api/v1/organizations/me",
                    headers={"Authorization": f"Bearer {browser_login.json()['access_token']}"},
                )
            ).status_code == 403
            browser_logout = await client.post(
                f"{browser_path}/logout", headers={"Origin": "http://localhost:5173"}
            )
            assert browser_logout.status_code == 204
            assert "supportflow_refresh" not in client.cookies
            assert (
                await client.post(f"{browser_path}/logout", headers=browser_origin)
            ).status_code == 204
            assert (
                await client.post(f"{browser_path}/refresh", headers=browser_origin)
            ).status_code == 401
    finally:
        async with owner_engine.begin() as connection:
            for user_id, organization_id in created:
                await connection.execute(
                    text("DELETE FROM users WHERE id = :id"), {"id": uuid.UUID(user_id)}
                )
                await connection.execute(
                    text("DELETE FROM organizations WHERE id = :id"),
                    {"id": uuid.UUID(organization_id)},
                )
        await owner_engine.dispose()
        await app_engine.dispose()
