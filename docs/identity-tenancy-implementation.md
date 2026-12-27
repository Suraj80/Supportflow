# Identity and tenancy: next implementation slice

This document records the identity and tenancy slice of the [SupportFlow v2 implementation plan](implementation-plan.md). The API now has `GET /api/v1/organizations/me`, backed by PostgreSQL Row-Level Security (RLS) and a two-organization isolation test. Customer chat, document ingestion, agent tools, and refunds come after this foundation.

## Current implementation

- FastAPI exposes health, registration, login, refresh, logout, and the protected organization route. The React starter page still calls the versioned health route through Vite's proxy.
- Alembic enables `pgvector` and creates the identity tables and RLS policies. Normal API sessions use a restricted database role; migrations use the owner role.
- Compose starts PostgreSQL, Redis, and pgAdmin. CI runs backend lint and integration tests against PostgreSQL, then builds the frontend.
- Backend unit and integration tests cover token validation, role checks, tenant isolation, refresh replay, and concurrent refresh attempts.

## Implementation design

### 1. Database roles and schema

1. Add a local database bootstrap step that creates a `supportflow_app` login role without superuser, table-owner, or `BYPASSRLS` privileges. Read its password from a new local environment setting. Keep the existing database owner for Alembic; do not run normal API queries as that owner. Document how to run the bootstrap step on an existing Compose volume as well as a fresh one.
2. Split database configuration into a migration URL for Alembic and an application URL for FastAPI. Update `.env.example`, settings, and the setup instructions; keep credentials out of source control. Grant the application role only the schema and table/sequence privileges it needs.
3. Add an Alembic migration for `organizations` (UUID primary key, name, timestamps), `users` (UUID primary key, unique normalized email, password hash, active flag, timestamps), and `organization_members` (organization ID, user ID, role, timestamps, unique membership). Roles are `org_admin` and `reviewer`. Users are global identities; organizations and memberships are tenant-owned.
4. Add `refresh_tokens` with organization ID, user ID, token identifier/hash, token family, expiry, consumption/revocation state, and timestamps. Index organization ID first on tenant-owned tables and add foreign keys and uniqueness constraints needed for atomic refresh rotation.
5. Enable and force RLS on every tenant-owned table in this slice. Policies must compare its organization ID (or `organizations.id`) to `current_setting('app.current_org', true)` and deny access when the setting is absent. Cover reads and writes, including `WITH CHECK` on inserts and updates. Run migrations with the owner connection and test requests with `supportflow_app`.

### 2. Authentication and trusted tenant context

1. Use FastAPI Users with its async SQLAlchemy integration for user management and password verification, and its JWT strategy for short-lived access tokens. Build the project-specific auth routes around those components. Do not implement password hashing or JWT cryptography by hand.
2. `POST /api/v1/auth/register` creates a user, an organization, and its `org_admin` membership in one transaction. For this unauthenticated bootstrap, the backend generates the organization UUID and sets it as transaction-local tenant context before inserting tenant-owned rows. `POST /api/v1/auth/login` accepts email and password and returns an access token and refresh token. Start with one organization membership per login; the schema can support multiple memberships later.
3. Access tokens expire after 15 minutes and carry signed user and organization identifiers. On each protected request, validate the token, then verify the active user and membership in the database. Read the role from the membership record so role changes take effect without waiting for token expiry.
4. Refresh tokens expire after 14 days. `POST /api/v1/auth/refresh` locks the presented token record, consumes it, and issues a replacement in the same family and transaction. Reuse of a consumed token revokes the family and returns 401. `POST /api/v1/auth/logout` revokes the current refresh-token family. Store only a hash of each refresh token; never log token values.
5. Build one database-session dependency that sets `app.current_org` with transaction-local `SET LOCAL`/`set_config(..., true)` after validating trusted token claims and before querying tenant-owned tables. Recheck membership within that tenant context. Ensure the transaction ends before the pooled connection is reused. Never accept an organization ID from request parameters as authorization by itself.
6. `GET /api/v1/organizations/me` requires an access token and returns the caller's organization ID, name, and current role. Return 401 for missing, expired, or invalid tokens; 403 for a valid user without active membership. Keep the existing health routes public.

### 3. Tests and completion criteria

- Unit tests cover token expiry, refresh rotation, consumed-token replay, and role checks.
- Integration tests run against PostgreSQL as `supportflow_app`. Create organizations A and B; prove A cannot read, update, or insert B's rows, including through direct SQL and the API. Verify that missing tenant context returns no tenant data and that a reused pooled connection does not retain the previous tenant.
- API tests cover registration, login, refresh, logout, `/organizations/me`, invalid credentials, inactive users, and removed membership. Test concurrent refresh attempts so only one replacement succeeds.
- CI runs Ruff, the backend test suite with PostgreSQL, and the frontend build. The slice is complete when all checks pass and the two-tenant isolation test runs in CI.

## Test the current implementation

These checks validate the current identity and tenancy slice. Run the commands in PowerShell from the repository root unless a step changes directories. You need Docker Desktop, Python 3.12 with `uv`, and Node.js 22.12 or newer. If dependencies are not installed, run `./scripts/setup.ps1` first; it preserves an existing `.env` file, installs packages, bootstraps the restricted role, and applies migrations.

1. Start and inspect the local services:

   ```powershell
   docker compose --env-file .env up -d postgres redis pgadmin
   docker compose --env-file .env ps
   ```

   PostgreSQL and Redis should report healthy. pgAdmin should be running at `http://127.0.0.1:5050`.

2. Create or update the restricted application role and apply migrations. This works with an existing Compose volume:

   ```powershell
   .\scripts\bootstrap-db.ps1
   Push-Location backend
   .\.venv\Scripts\alembic.exe current
   Pop-Location
   ```

   The current revision should be `0002_identity_tenancy`.

3. Start the API in one terminal:

   ```powershell
   .\backend\.venv\Scripts\uvicorn.exe app.main:app --reload --app-dir backend
   ```

   In another terminal, check both public routes:

   ```powershell
   Invoke-RestMethod http://127.0.0.1:8000/health
   Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
   ```

   Both should return HTTP 200 with `status` set to `ok`. API documentation is at `http://127.0.0.1:8000/docs`.

4. Start the web app in a separate terminal opened at the repository root:

   ```powershell
   Set-Location apps/web
   npm run dev
   ```

   Open `http://127.0.0.1:5173`. The starter page should display **API connected (v1)**. If it reports that the API is unreachable, check that the first terminal is still running on port 8000.

5. Run the backend tests and static checks in another terminal opened at the repository root:

   ```powershell
   Push-Location backend
   .\.venv\Scripts\ruff.exe check app alembic tests
   .\.venv\Scripts\pytest.exe -q
   Pop-Location
   Push-Location apps/web
   npm run build
   Pop-Location
   ```

   The integration suite requires the local PostgreSQL service, application role, and migrations. The web page currently tests API liveness only; use `/docs` or the examples in the README to exercise the identity API.

