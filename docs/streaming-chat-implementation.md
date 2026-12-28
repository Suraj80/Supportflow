# Streaming customer chat implementation plan

## Goal and current state

Complete the remaining Phase 1 walking skeleton: a customer can open a merchant's hosted chat page, send a message, watch an AI reply stream, and return to the same conversation. Conversations and messages must be tenant scoped and survive a page reload. A disconnected client can resume the event stream without starting a second model run.

The repository currently has organization and staff authentication, PostgreSQL RLS, a React merchant workspace, Redis, and backend/frontend test infrastructure. It has no customer identity, conversations, messages, chat routes, model adapter, or chat UI. This plan adds a **guest chat session** for public, general support questions. It does not grant access to orders, refunds, merchant documents, or staff APIs.

## Decisions for this slice

- Use a hosted route, `/chat/:organizationSlug`, rather than an embeddable widget. Give each organization a unique public chat slug when it is created. The slug selects a tenant; it is not an authentication secret.
- Issue an opaque, short-lived guest session token from the API. Store only its hash in PostgreSQL, bind it to one organization, and require it on every conversation and stream request. The web client can keep the token in `sessionStorage` so a reload restores the chat. Never use a staff token for the public chat.
- Use `fetch` with a streamed SSE response, allowing an `Authorization` header and a resume cursor. Do not place the guest token in a URL.
- Use a small model adapter with the model name and provider credentials supplied through environment variables. Keep a deterministic fake adapter for tests. Choose the provider/model through configuration when running the live demo; no provider key is required for automated tests.
- Persist each stream event before exposing it to a client. A worker owns generation independently of the SSE connection. A unique client message ID prevents duplicate submissions from starting another run.

## Implementation sequence

### 1. Schema and tenant access

1. Add an Alembic migration and SQLAlchemy models for `public_chat_slug` on organizations, `chat_sessions`, `conversations`, `messages`, `chat_runs`, and `chat_events`. Include organization IDs on all tenant-owned rows, foreign keys, timestamps, status constraints, and indexes for conversation history and event replay. Give chat events a monotonically increasing ID usable as a resume cursor.
2. Add unique constraints for `(conversation_id, client_message_id)` and one generation run per accepted customer message. Store guest token hashes and expiry, never raw tokens.
3. Add RLS policies and grants for the restricted application role. Set `app.current_org` inside each database transaction, as the identity code does today. Enforce both organization and guest-session ownership when loading a conversation, its messages, or its events. Test direct cross-tenant queries as well as API access.
4. Backfill existing organizations with unique slugs and generate a slug during registration. Expose the hosted chat link in the merchant workspace.

### 2. Guest session and conversation API

Add a `chat` module and `/api/v1/chat` router:

| Endpoint | Purpose |
| --- | --- |
| `POST /sessions` | Resolve a public organization slug and issue a tenant-bound guest token with expiry. |
| `POST /conversations` | Create a conversation owned by the guest session. |
| `GET /conversations/{id}/messages` | Return ordered, paginated persisted history for that session. |
| `POST /conversations/{id}/messages` | Validate and save a customer message, enqueue one chat run, and return its run ID. Require a `client_message_id` for retry safety. |
| `GET /conversations/{id}/events?after=<id>` | Replay authorized persisted events after the cursor, then follow new events as SSE. |

Use the guest token in an `Authorization: Bearer` header. Reject expired tokens, mismatched tenants or sessions, unknown conversations, oversized messages, and unsupported request bodies with clear errors. A public slug grants access only to the general chat entry point; it must never authorize private customer data or staff operations. Add per-IP/session and per-organization limits before invoking a paid model, plus input, output, concurrency, and timeout caps.

### 3. Generation and resumable streaming

1. Add a chat-generation worker using the existing Redis service for job notification, with PostgreSQL as the source of truth for queued runs and events. On startup, reconcile abandoned runs: mark interrupted runs failed and publish a terminal error event, without silently starting a second model response.
2. Give the model a versioned system instruction that keeps it within general support. Until document retrieval exists, it must not claim to know a merchant's specific policies or invent citations. Save the completed assistant message and a terminal `done` event; save a safe `error` event on timeout or provider failure.
3. Emit SSE events such as `delta`, `done`, and `error`, each with a persisted event ID. On reconnect, replay events strictly after the supplied cursor and continue following the same run. Send heartbeat comments while idle. A page reload also fetches saved messages, so completed replies remain visible after event retention expires.
4. Make the producer independent of the HTTP connection. Closing the browser must not cancel a queued or running reply. Keep event replay bounded and document a retention period; only finalized messages are permanent conversation history.

### 4. Customer web UI

1. Add the hosted chat page and route without requiring merchant sign-in. Provide a scrollable message area, composer, sending/streaming states, retry/error state, and accessible status announcements. Keep the composer visible within the viewport on mobile and desktop.
2. Create or restore the guest session and conversation from `sessionStorage`. Load saved history first, then reconnect with the last event ID. Render streamed text as plain text; do not inject model output as HTML.
3. Assign each outgoing message a client-generated ID and reuse it on network retry. Disable duplicate submission while the same message is pending. Show a clear explanation if a session has expired and start a fresh chat only after the user chooses to do so.
4. Put a working “Open customer chat” link on the existing merchant workspace once the organization slug is available.

### 5. Verification and acceptance

Add focused tests at the layer where each behavior lives:

- **Backend integration:** two organizations and two guest sessions cannot read or write each other's conversations, messages, or events; direct restricted-role SQL remains tenant scoped. Expired/forged tokens and guessed conversation IDs fail.
- **Streaming integration:** event IDs are ordered; reconnect with a cursor replays only missed events; disconnect does not start or cancel a model run; repeat submission with the same client message ID returns the same run; model timeout produces one terminal error.
- **Frontend unit:** history restore, streamed text, retry with the same ID, session expiry, and safe plain-text rendering.
- **Browser end to end:** open the merchant's hosted chat link, send a message using the fake model, watch it stream, reload, and see the saved exchange. Verify a small viewport keeps the composer accessible.

Run the existing checks plus the new chat tests:

```powershell
Push-Location backend
.\.venv\Scripts\ruff.exe check app alembic tests
.\.venv\Scripts\pytest.exe -q
Pop-Location
Push-Location apps/web
npm test
npm run build
npm run test:e2e
Pop-Location
```

For a live manual check, start PostgreSQL, Redis, the API, the chat worker, and Vite; configure a model name and provider key in local `.env`; register an organization; open its customer chat link; send a general question; then reload mid-reply and confirm it resumes without a duplicate answer. Also confirm a second organization cannot access that conversation.

**Done when:** the hosted chat works end to end with the fake model in automated tests and with a configured provider in a manual demo; saved history and stream resume work; tenant and guest-session isolation tests pass; existing identity and frontend checks still pass.

## Follow-on work

The next slice adds document ingestion, tenant-filtered retrieval, citations, and an answer-quality evaluation baseline. Verified customer identity, order lookup, human handoff, and refund approval remain later slices. The guest chat must continue to deny those capabilities until their separate authorization flows exist.
