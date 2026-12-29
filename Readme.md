# SupportFlow v2

SupportFlow v2 is a proposed multi-tenant AI support system for e-commerce merchants. A single tool-using agent answers policy questions from merchant documents with citations, looks up authenticated customers' orders, and can request refunds. A refund is never executed by the model: it pauses for a human reviewer, then resumes through an idempotent workflow that must execute the side effect exactly once.

This repository contains a FastAPI API with organization registration, login, refresh-token rotation, tenant-scoped guest chat, document ingestion and retrieval, human handoff, PostgreSQL RLS, and integration tests. The React/Vite app has registration, sign-in, session restoration, a protected workspace with knowledge document management and a staff inbox, and a hosted customer chat page. Agent tools and refund approvals are still planned. The PRD describes a development blueprint; its performance, quality, availability, and recovery figures are targets to measure and report, not guarantees.

## Product goals

- Ground policy answers in tenant-filtered documents, cite sources, and refuse when evidence is insufficient.
- Prevent cross-tenant data exposure through PostgreSQL Row-Level Security (RLS), scoped application context, and tenant-aware retrieval and caches.
- Require human approval for every refund and make execution idempotent across retries, crashes, and duplicate actions.
- Support customer handoff to a human, with conversation ownership preventing the agent from replying while a human owns the conversation.
- Bound model usage, steps, latency, and cost; capture redacted traces and audit events.
- Catch answer-quality, security, and workflow regressions with automated evaluations and tests.

## Scope

### MVP (P0)

Tenant and user identity with backend-enforced roles; PDF, Markdown, and text ingestion; tenant-filtered retrieval with citations; a versioned single agent and fixed tool allowlist; order lookup; refund request and approval inbox; streaming customer chat over SSE; human handoff and ticket ownership; audit logs, traces, quotas, evaluation harness, security suite, and deployment path.

### Later (P1)

Hybrid retrieval and reranking, handoff email notification, an embeddable widget, minimal agent configuration UI, conversation summaries, and a simple analytics page.

### Experiment (P2)

Benchmark a router-plus-specialists multi-agent variant against the stable single-agent system using the same tools and full evaluation set. The comparison and failure analysis are deliverables regardless of which performs better.

### Explicitly out of scope

Visual workflow builder, MCP integrations, billing and subscriptions, Google OAuth/SSO, multi-agent supervisor in the MVP, sentiment agent, general multilingual support, website/Word/CSV/Notion/Drive ingestion, branding customization, landing page, super-admin portal, and WCAG certification claims.

## Architecture and proposed stack

The PRD proposes a modular monolith with asynchronous workers, not microservices:

| Area | Proposed choice |
| --- | --- |
| Web | React, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query |
| API | Python, FastAPI, Pydantic, SQLAlchemy 2 async, Alembic |
| Data | PostgreSQL with pgvector; RLS on tenant-owned tables |
| Agent workflow | LangGraph with PostgresSaver checkpoints |
| Model access | LiteLLM or LangChain chat models; decision remains open |
| Embeddings | Small local model for development; hosted model for demo |
| Queue and cache | Redis with Arq or Dramatiq; decision remains open |
| Streaming | SSE for customer chat; Redis pub/sub for inbox events |
| Observability | OpenTelemetry and self-hosted Langfuse |
| Verification | Pytest, Vitest, Playwright, and k6 or Locust |
| Delivery | Docker and GitHub Actions; Terraform with ECS Fargate or one VM using Compose and Caddy |

The backend owns authentication, tenant context, business rules, tool validation, persistence, and side effects. Every tool call receives server-injected tenant and customer identity; the model cannot choose or override them and has no direct database or arbitrary URL access. Domain services are called from graph nodes; graph state and business logic stay in separate modules.

Refund requests create a pending approval and interrupt the LangGraph run. Reviewers approve or reject in the inbox. Approval transitions are atomic; execution uses an idempotency key and transactional outbox so retries or crashes cannot duplicate or lose the side effect. Customer-visible answers are guarded for citation presence and URL/image allowlists.

## Repository layout

```text
apps/web/                 React identity UI, customer chat, and staff inbox
backend/app/api/v1/        Versioned HTTP and SSE routes
backend/app/core/          Settings, auth dependencies, tenant context, limits
backend/app/db/            Database setup and shared persistence helpers
backend/app/modules/       Modular-monolith business domains
backend/app/agent/         LangGraph workflow, nodes, tools, output guardrails
backend/workers/           Ingestion, outbox, and approval-expiry workers
backend/alembic/           Database schema migrations
backend/tests/             Unit, integration, end-to-end, and security suites
evals/                     Labeled datasets, run results, and published reports
docs/                      Architecture, ADRs, security, and operations guidance
infra/                     Docker assets and deployment infrastructure
scripts/                   Local development and maintenance helpers
.github/workflows/         Backend lint/tests and frontend build CI
```

The `.gitkeep` files preserve planned directories whose implementation belongs to later slices.

## Implementation plan

The PRD's part-time roadmap is approximately 4-6 months, organized as vertical slices. Weeks are estimates, not commitments. Keep each phase deployable and retain evaluation, tenant-isolation, and approval safeguards throughout.

| Phase | Approx. weeks | Deliverable |
| --- | --- | --- |
| 1. Walking skeleton | 1-3 | Docker and CI; auth; one tenant-scoped endpoint with RLS; streaming chat shell; deployed LLM reply |
| 2. Knowledge and evaluations | 4-8 | Document ingestion and retrieval with citations; evaluation harness v1; measured baseline |
| 3. Agent and handoff | 9-12 | Single agent with allowlisted tools; ticket creation; inbox and ownership state machine |
| 4. Approval workflow | 13-16 | Mock store; refund request; interrupt/resume; idempotent execution; transactional outbox |
| 5. Hardening | 17-20 | Security suite; failure injection; load test; observability and cost controls |
| 6. Polish | 21-24 | Hybrid search and reranker comparison; docs, ADRs, demo video, evaluation report |

If behind schedule, cut P1 features first. Do not cut the evaluation harness, tenant-isolation tests, or approval workflow.

## Evaluation and acceptance

Build the evaluation harness before tuning prompts or retrieval. The proposed dataset contains roughly 100-200 items: policy questions with expected source chunks, unanswerable questions, order and refund scenarios, handoff triggers, and injection/isolation attempts. Track retrieval recall@k and MRR, faithfulness, citation accuracy, correct-refusal rate, tool-call accuracy, resolution and handoff quality, cost, and latency. Run a smoke set on each pull request and the full set nightly or on demand; establish the baseline before setting merge thresholds.

Acceptance scenarios include searchable document onboarding, cited and refused answers, customer-scoped order lookup, approved and rejected refunds, duplicate approval and crash recovery, takeover during generation, zero cross-tenant reads under adversarial testing, injection and exfiltration resistance, safe budget-limit fallback, useful execution traces, and documented deployment.

The PRD proposes (and does not guarantee) p95 REST latency below 500 ms excluding agent runs, p95 first streamed token below 5 seconds at tested load, 50 concurrent conversations, and searchable processing of a 50-page PDF within a few minutes. Measure and publish results with test conditions; do not claim an availability SLA for the demo.

## Open decisions

Resolve and record decisions as ADRs before they shape implementation: LLM provider and budget, hosting target (ECS Fargate or one VM), embedding model, whether the MVP includes an embedded widget or hosted chat page, and evaluation thresholds after the first baseline. The PRD also leaves the chat-model integration option (LiteLLM or LangChain) and worker library (Arq or Dramatiq) open.

## Getting started

### Prerequisites

- Docker Desktop with Docker Compose
- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js 22.12 or newer and npm

### Start local services

From the repository root in PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose --env-file .env up -d postgres redis pgadmin
uv sync --project backend --extra dev
Push-Location apps/web
npm install --no-audit --no-fund
Pop-Location
.\scripts\bootstrap-db.ps1
```

Or run `./scripts/setup.ps1` to perform those setup steps. It starts PostgreSQL, Redis, and pgAdmin, installs dependencies, creates the restricted `supportflow_app` role, and applies migrations. The script keeps an existing `.env` file and uses the local-only credentials from `.env.example` only when creating a new one. The lockfiles are committed to pin resolved dependencies.

The API uses `APP_DATABASE_URL` as the restricted role; Alembic and the role bootstrap use `DATABASE_URL` as the database owner. `APP_DB_PASSWORD` must match the password in `APP_DATABASE_URL`. Existing local `.env` files without these keys use the defaults in `.env.example`. Set a unique `JWT_SECRET` before using a non-local environment; the included value is for local development only.

Open pgAdmin at `http://127.0.0.1:5050`. Sign in with `PGADMIN_DEFAULT_EMAIL` and `PGADMIN_DEFAULT_PASSWORD` from `.env` (defaults: `admin@supportflow.dev` and `supportflow_admin_dev`). The `SupportFlow Local` database connection is preloaded; when prompted for the database password, use `POSTGRES_PASSWORD` from `.env` (default: `supportflow_dev`).

Start the API in one terminal:

```powershell
.\backend\.venv\Scripts\uvicorn.exe app.main:app --reload --app-dir backend
```

Start the web app in another terminal from the repository root:

```powershell
Set-Location apps/web
npm run dev
```

Open `http://127.0.0.1:5173` for the public landing page. Use `/login` to sign in or create a workspace; after sign-in, the dashboard is at `/dashboard`. The API docs are at `http://127.0.0.1:8000/docs`. Run `.\scripts\bootstrap-db.ps1` after changing database settings or on an existing Compose volume that predates the identity slice. `docker compose down` stops the local services; named volumes retain their data. Add `.env` secrets locally and never commit them.

The local Compose defaults publish PostgreSQL on `127.0.0.1:15432` and Redis on `127.0.0.1:16379`; adjust `.env` if those ports are occupied. Guest chat uses the built-in fake reply by default, so no model key is needed locally.

### Try customer chat

Apply the latest migration with `.\scripts\bootstrap-db.ps1`, then start the API and web app as above. The API starts the chat worker automatically. For a separate worker process, set `CHAT_EMBEDDED_WORKER=false` in `.env`, restart the API, then run:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.modules.chat.worker
```

Register or sign in to a merchant workspace, then choose **Open customer chat**. The public page is `/chat/<organization slug>`. It creates a guest session, saves messages, and resumes an in-progress stream after reload. For a live model, set `CHAT_MODEL`, `CHAT_MODEL_URL`, and `CHAT_MODEL_API_KEY` in local `.env`, then restart the API (and the separate worker if used). The endpoint must support OpenAI-compatible streamed chat completions. Keep `CHAT_QUEUE` the same for the API and any separate worker; use a different queue for isolated test environments. To verify provider access without displaying the key, run `.\.venv\Scripts\python.exe scripts\check_chat_model.py` from `backend`. Orders and refunds are not connected yet.

### Try knowledge retrieval

Apply migrations with `.\scripts\bootstrap-db.ps1` and restart the API. Sign in as an organization admin, then use **Knowledge documents** in the workspace to upload a PDF, Markdown, or UTF-8 text file up to 10 MB. The list changes from queued to processing to ready (or failed). Scanned PDFs require selectable text. Duplicate file content within one organization is rejected. Admins can reindex or delete documents; a ready version remains searchable during reindexing.

The API starts an embedded indexing worker by default. To run it separately, set `KNOWLEDGE_EMBEDDED_WORKER=false` and run `.\.venv\Scripts\python.exe -m app.modules.knowledge.worker` from `backend`. Keep `KNOWLEDGE_QUEUE` the same for the API and worker. Set `EMBEDDING_MODEL=text-embedding-3-small` to use the configured provider, with `EMBEDDING_API_KEY` or a fallback to `CHAT_MODEL_API_KEY`; `EMBEDDING_URL` can point to a compatible provider. The local `.env.example` uses fake embeddings so it works without a provider key. For local deterministic tests, set `EMBEDDING_MODEL=fake` and `CHAT_MODEL=fake`. Reindex documents after changing the embedding model. From `backend`, run `.\.venv\Scripts\python.exe scripts\check_knowledge_provider.py` to check the live embedding and grounded answer paths without printing credentials.

To check behavior manually, upload a short policy with a unique fact, wait for **ready**, ask about that fact in customer chat, and check the answer and displayed filename/page or section. Ask an unrelated question and check for a refusal. Upload different policies in two workspaces and confirm each chat cites only its own documents. Delete a policy and check that it no longer contributes to new answers. Historical chat keeps its citation label even if the source is removed later.

For a repeatable quality check, upload `evals/knowledge_sample.md` to a test workspace and wait for **ready**. From `backend`, run `.\.venv\Scripts\python.exe scripts\evaluate_knowledge.py <organization UUID>`. It prints per-question retrieval, answers, citations, recall@5, MRR, citation accuracy, and refusal accuracy for `evals/knowledge_cases.json`. The six-case sample is a smoke baseline, not a production quality claim; expand it with representative merchant policies before tuning thresholds.

### Try human handoff

Apply the latest migration with `.\scripts\bootstrap-db.ps1` and restart the API. In customer chat, choose **Talk to a person**. The customer can keep messaging while waiting. Sign in as an organization admin or reviewer, open **Inbox**, claim the ticket, reply, then resolve it. The customer sees the staff reply in the same chat and can start a new AI chat after resolution. An assignee or admin can release a claim back to the queue.

The chat worker also hands off after two consecutive unsupported document answers or model failures. A supported reply resets the count. Handoff cancels a queued or running AI reply; the browser removes partial AI text and the server does not save a partial assistant message. New staff and customer messages refresh by polling. Ticket summaries use the configured chat provider when available, with recent messages as a fallback. Email notifications, order and refund tools, and additional ticket statuses are not part of this release.

### Try the identity API

Use the API docs or these PowerShell commands after starting the API:

```powershell
$demoEmail = "admin-$((New-Guid).ToString('N'))@example.com"
$registration = @{ email = $demoEmail; password = "a-local-demo-password"; organization_name = "Demo Store" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/register -ContentType application/json -Body $registration
$credentials = @{ email = $demoEmail; password = "a-local-demo-password" } | ConvertTo-Json
$tokens = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login -ContentType application/json -Body $credentials
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/organizations/me -Headers @{ Authorization = "Bearer $($tokens.access_token)" }
```

Registration creates an organization and its admin. The access token lasts 15 minutes; the refresh token lasts 14 days. The browser uses an HttpOnly refresh cookie through `/api/v1/auth/browser/*`, so the session survives a reload without placing refresh tokens in JavaScript storage. API clients can continue using the JSON token endpoints. Set `BROWSER_ORIGIN` to the web app's origin when deploying; its local default is `http://127.0.0.1:5173`.

### Run checks

```powershell
Push-Location backend
.\.venv\Scripts\ruff.exe check app alembic tests
.\.venv\Scripts\pytest.exe -q
Pop-Location
Push-Location apps/web
npm test
npm run build
Pop-Location
```

The backend integration tests require PostgreSQL, Redis, the restricted application role, and the migrations. They verify identity, RLS, guest ownership, idempotent chat sends, event replay, document indexing, citations, refusal, and tenant isolation. `npm run test:e2e` from `apps/web` starts isolated local API and Vite servers with fake chat and embeddings; Playwright uses installed Chrome on Windows and its Chromium browser in CI. See the [streaming chat plan](docs/streaming-chat-implementation.md) for that slice.

## Source of truth

Product scope, requirements, roadmap, targets, acceptance criteria, and risks are based on the proposed SupportFlow v2 PRD. When requirements change, update the implementation plan and relevant architecture decision records alongside the product behavior.
