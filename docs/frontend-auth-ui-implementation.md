# Frontend identity UI implementation plan

This document records the UI slice after [identity and tenancy](identity-tenancy-implementation.md). The React app now has merchant registration, login, and a protected organization workspace entry screen. The backend also has cookie-based browser auth endpoints alongside its JSON token endpoints.

## Goal and user flow

1. A merchant enters an organization name, email, and password to create a workspace. On success, sign them in and show their organization name and `org_admin` role.
2. An existing user signs in with email and password and sees the same protected workspace screen. A page reload restores the session while the refresh token is valid.
3. Signing out revokes the refresh-token family, clears the browser cookie, and returns to the login form. An expired or invalid session also returns to login without showing protected data.
4. Keep this screen honest about the current product: it is a workspace entry page. Chat, documents, approvals, reviewer management, and password reset are later features.

## API and session changes

- Keep the existing JSON auth endpoints for API clients. Add browser endpoints under `/api/v1/auth/browser`: `POST /login` accepts `{email, password}`, `POST /refresh` reads a cookie, and `POST /logout` clears it. Reuse the current auth and refresh services so both transports apply the same membership checks, rotation, and replay detection.
- Browser login and refresh responses return `{access_token, token_type}`. Set the refresh token only in a `supportflow_refresh` cookie: `HttpOnly`, `SameSite=Strict`, path `/api/v1/auth/browser`, 14-day maximum age, and `Secure` outside local HTTP development. Rotate the cookie on every refresh. Browser logout should be idempotent and return 204 while clearing the cookie.
- Serve the web app and API through the same origin (`/api` already proxies to FastAPI in Vite). Reject unexpected `Origin` values on cookie-authenticated POSTs; add a configured allowed browser origin for deployment. Do not expose the refresh token in browser endpoint JSON or JavaScript storage.
- Keep the access token only in React memory. On app startup, call browser refresh once to restore the session, then call `/api/v1/organizations/me` with `Authorization: Bearer <access_token>`. If an authenticated request gets 401, share one in-flight refresh across requests and retry once. If refresh fails, clear in-memory auth state and show login. A 403 membership response shows an access-denied state rather than silently retrying.
- Registration still uses `POST /api/v1/auth/register`, which returns user and organization IDs. Immediately call browser login with the submitted credentials; if that second call fails, explain that the workspace was created and offer the login form.

## React implementation

- Add a small typed API module for register, browser login/refresh/logout, and organization lookup. Handle non-2xx responses in one place and never include passwords or tokens in error logs.
- Replace the starter health panel with a responsive auth layout: **Sign in** and **Create workspace** views, labeled email and password fields, an organization-name field for registration, clear required-field and password-length validation, submit loading states, and inline server errors. Disable duplicate submission while a request is pending.
- Add an auth provider or equivalent top-level state with `checking`, `signed_out`, `signed_in`, and `access_denied` states. Use the existing TanStack Query client for `/organizations/me`; clear its organization cache on logout or session failure. A signed-in view shows organization name, role, and a Sign out button.
- Do not add React Router for this single screen. Keep the public auth forms and protected workspace as conditional views. Preserve keyboard access, visible focus, form labels, and status/error announcements.

## Verification and acceptance

- Add Vitest and React Testing Library. Test field validation, registration-to-login, wrong credentials, duplicate email, loading and error states, session restoration after reload, one shared refresh on concurrent 401s, 403 access denied, and logout cache clearing.
- Add backend tests for browser cookie attributes, rotation, replay, logout, and rejected origins. Keep the existing JSON auth tests passing.
- Add one Playwright flow against the local API and PostgreSQL: create a workspace, see its name and role, reload and stay signed in, sign out, and confirm the protected view is gone. Seed or generate a unique email and clean up test data.
- CI runs backend tests, frontend unit tests, frontend build, and the browser flow when the API and database are available. Manual check: run `./scripts/setup.ps1`, start API and Vite, open `http://127.0.0.1:5173`, then follow the same register, reload, and logout flow.

**Done when:** a fresh user can create a workspace and reach the protected screen, a returning user can sign in and survive a reload, sign-out revokes the session, and no refresh token is readable by frontend JavaScript.
