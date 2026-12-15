# Docket — Automated Expense-Claim Audit & Policy-Compliance Platform

Docket combines deterministic financial validation, duplicate detection, **FAISS**-backed policy RAG, a checkpointed **LangGraph** multi-agent pipeline, and a human-in-the-loop **React + TypeScript** review UI backed by **Supabase PostgreSQL**.

See the [docs/](docs/) directory for detailed specifications:
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — Current architecture, LangGraph flow, memory layers, typed tools, LLM resilience, security controls, and evaluation benchmarks
- [SYSTEM_DESIGN.md](docs/SYSTEM_DESIGN.md) — Complete data model, state machines, sequence flows, configuration reference, and REST/SSE API catalog
- [DESIGN.md](docs/DESIGN.md) — Frontend design system and keyboard-first conventions
- [FEATURES.md](docs/FEATURES.md) — Backend/frontend feature integration matrix
- [TARGETS.md](docs/TARGETS.md) — Accuracy, retrieval, latency, and security targets

## Implemented Components

### Backend & AI Pipeline (`backend/`, `alembic/`, `eval/`)
- **FastAPI API & Auth/RBAC** ([factory.py](backend/app/factory.py), [security.py](backend/app/core/security.py), [deps.py](backend/app/api/deps.py)): REST & SSE API (`/api/v1/*`), Argon2 password hashing, JWT bearer access tokens + rotating refresh/CSRF cookies, and role guards for `employee`, `reviewer`, and `admin`
- **Database, Migrations & Audit Chain** ([models.py](backend/app/db/models.py), [session.py](backend/app/db/session.py), [alembic/](alembic/)): SQLAlchemy 2.x + Alembic migrations configured for **Supabase PostgreSQL** (`DATABASE_URL`) with SQLite fallback for offline tests, plus SHA-256 hash-chained append-only `audit_events` guarded by a Postgres immutability trigger
- **Domain Services** ([services/](backend/app/services/)): `AuthService`, `ClaimService`, `DocumentService`, `ReviewService`, `PolicyService`, `RuleService`, `ChatService` (Ask-Why RAG Q&A), `InsightsService`, `OpsService`, `ChaosService`, `NotificationService`, and `AuditService`
- **LangGraph Orchestrator & Worker** ([graph.py](backend/app/workflow/graph.py), [checkpointer.py](backend/app/workflow/checkpointer.py), [router.py](backend/app/workflow/router.py), [runner.py](backend/app/worker/runner.py)): Durable `PostgresSaver` checkpoints (or `MemorySaver` on SQLite), S3/local document retrieval, OCR extraction (`pypdf`, `PyMuPDF`, plain text, optional Tesseract & Vision OCR), quality-gate interrupt/resume, SSE workflow streaming, bounded retries, and dead-letter queue (`DLQ`) tracking
- **Parallel Audit Agents & LLM Resilience** ([validation_agent.py](backend/app/agents/validation_agent.py), [duplicate_agent.py](backend/app/agents/duplicate_agent.py), [policy_rag_agent.py](backend/app/agents/policy_rag_agent.py), [synthesis_agent.py](backend/app/agents/synthesis_agent.py), [llm.py](backend/app/adapters/llm.py), [llm_resilience.py](backend/app/adapters/llm_resilience.py)): Deterministic `Decimal` math, GSTIN validation & rule caps, exact/fuzzy/doc-hash/image-dHash duplicate screening, date-scoped FAISS retrieval with verbatim citation verification, configurable 3-tier LLM chain (`groq` / `openai` / `gemini` primary -> fallback -> tertiary -> deterministic safe fallback), PII tokenization, and prompt-injection delimiters (`backend/prompts/`)
- **Policy Ingestion** ([extractor.py](backend/app/ingestion/extractor.py), [chunker.py](backend/app/ingestion/chunker.py), [rule_extractor.py](backend/app/ingestion/rule_extractor.py), [pipeline.py](backend/app/ingestion/pipeline.py)): Page-preserving extraction (`.pdf`, `.docx`, `.md`, `.txt`), section-aware chunking, FAISS indexing, and draft rule extraction for admin verification
- **Evaluation Harness** ([eval/run.py](eval/run.py)): Offline synthetic benchmark suite and CI regression gate

### Presentation Layer (`frontend/`)
- **React + TypeScript SPA** (`Vite`, TanStack Router/Query, Zod, Tailwind CSS, MSW):
  - **Auth & Shell**: [LoginPage.tsx](frontend/src/features/auth/LoginPage.tsx), [AppShell.tsx](frontend/src/features/shell/AppShell.tsx), [CommandPalette.tsx](frontend/src/features/shell/CommandPalette.tsx)
  - **Claim Submission & Clarifications**: [SubmitPage.tsx](frontend/src/features/submit/SubmitPage.tsx), [FixFieldsPage.tsx](frontend/src/features/fix-fields/FixFieldsPage.tsx), [InboxPage.tsx](frontend/src/features/inbox/InboxPage.tsx)
  - **Review Queue, Evidence & Ask-Why**: [QueuePage.tsx](frontend/src/features/queue/QueuePage.tsx), [ClaimPage.tsx](frontend/src/features/claim/ClaimPage.tsx), [EvidencePage.tsx](frontend/src/features/evidence/EvidencePage.tsx), [DocumentPage.tsx](frontend/src/features/document/DocumentPage.tsx), [TracePage.tsx](frontend/src/features/trace/TracePage.tsx), [AskWhyPage.tsx](frontend/src/features/chat/AskWhyPage.tsx)
  - **Policies, Insights & Audit/Ops**: [PoliciesPage.tsx](frontend/src/features/policies/PoliciesPage.tsx), [InsightsPage.tsx](frontend/src/features/insights/InsightsPage.tsx), [LogPage.tsx](frontend/src/features/log/LogPage.tsx)

## Repository Layout

```text
.
├── alembic/        # Database schema migrations
├── backend/        # FastAPI app, LangGraph pipeline, prompts, and backend/.venv
├── contracts/      # Exported JSON Schemas shared with frontend Zod checks
├── data/           # Local FAISS policy index and local document storage
├── docs/           # Architecture, design, feature matrix, and targets
├── eval/           # Offline AI evaluation suite and CI baseline
├── frontend/       # React + TypeScript SPA (pnpm)
├── scripts/        # Demo seed/reset, secret rotation, backup & load utilities
└── tests/          # Backend pytest suite
```

## Quickstart

### 1. Environment Configuration (`.env`)
If starting fresh without an `.env` file, copy [.env.example](.env.example) to `.env`:
- **PowerShell**: `Copy-Item .env.example .env`
- **Command Prompt (CMD)**: `copy .env.example .env`
- **Bash (Git Bash / macOS / Linux)**: `cp .env.example .env`

Then configure:
- `SECRET_KEY` (32+ chars) and `DATABASE_URL` (e.g., Supabase PostgreSQL Session Pooler URI on port `5432` with `postgresql+psycopg://...` and `?sslmode=require`, or `sqlite:///./data/docket.db` for local SQLite).
- LLM providers as needed (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL`, plus optional `LLM_FALLBACK_*` and `LLM_TERTIARY_*` variables for `groq`, `gemini`, `openai`, or `fallback`).

### 2. Backend Setup & Start (from repo root)

*(Running `python scripts/seed_demo.py` is optional; it seeds demo users, a sample policy, FX rates, and sample claims idempotently.)*

**PowerShell**
```powershell
$env:UV_PROJECT_ENVIRONMENT = "backend/.venv"
uv sync --frozen
.\backend\.venv\Scripts\Activate.ps1
python -m alembic upgrade head
python scripts/seed_demo.py
python -m uvicorn backend.app.main:app --reload
```

**Command Prompt (CMD)**
```bat
set "UV_PROJECT_ENVIRONMENT=backend/.venv"
uv sync --frozen
call backend\.venv\Scripts\activate.bat
python -m alembic upgrade head
python scripts\seed_demo.py
python -m uvicorn backend.app.main:app --reload
```

**Bash (Git Bash on Windows / macOS / Linux)**
```bash
export UV_PROJECT_ENVIRONMENT=backend/.venv
uv sync --frozen
source backend/.venv/Scripts/activate   # Windows Git Bash (use backend/.venv/bin/activate on macOS/Linux)
python -m alembic upgrade head
python scripts/seed_demo.py
python -m uvicorn backend.app.main:app --reload
```

- Backend API runs on `http://127.0.0.1:8000` (OpenAPI docs at `http://127.0.0.1:8000/docs` in non-production mode, liveness at `/api/v1/healthz`, readiness at `/api/v1/readyz`).

### 3. Backend Checks (from repo root, with `backend/.venv` active)

These commands are identical in PowerShell, CMD, and Bash once `backend/.venv` is activated (or prefix with `uv run --active`):

```bash
python -m ruff check backend tests alembic scripts eval
python -m ruff format --check backend tests alembic scripts eval
python -m mypy backend eval
python -m alembic check
python -m pytest -v
python -m eval.run --ci-small
```

### 4. Standalone Worker (optional, Redis mode only)

With the default `QUEUE_BACKEND=memory`, jobs are drained inside the API process via the UI or `POST /api/v1/claims/{claim_id}/process`, `POST /api/v1/worker/drain`, and `POST /api/v1/worker/drain-policies`. When `QUEUE_BACKEND=redis` is enabled in `.env`, activate `backend/.venv` in a separate terminal at the repo root and start the worker:

**PowerShell**
```powershell
.\backend\.venv\Scripts\Activate.ps1
python -m backend.app.worker.runner
```

**Command Prompt (CMD)**
```bat
call backend\.venv\Scripts\activate.bat
python -m backend.app.worker.runner
```

**Bash (Git Bash on Windows / macOS / Linux)**
```bash
source backend/.venv/Scripts/activate   # Windows Git Bash (use backend/.venv/bin/activate on macOS/Linux)
python -m backend.app.worker.runner
```

### 5. Frontend (in a separate terminal, `pnpm`)

These commands work identically in PowerShell, CMD, and Bash:

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm typecheck
pnpm lint
pnpm knip
pnpm test
pnpm build
pnpm check:bundle
pnpm dev
```

Frontend dev server runs on `http://localhost:5173` and proxies `/api/*` to `http://127.0.0.1:8000`.

## Login Credentials

The following accounts are provisioned in the connected Supabase PostgreSQL database:

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@docket.com` | `Admin@1234` |
| Employee | `employee@docket.com` | `Employee@1234` |

- **Additional users**: Sign in as Admin and open **Policies -> Create user** (or open **Create user** from the account menu) to provision more `employee`, `reviewer`, or `admin` accounts.
- **Fresh empty database**: When zero admin accounts exist yet, `/login` automatically enables a one-time **First admin** setup tab.
