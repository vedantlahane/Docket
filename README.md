# Docket — Backend API, LangGraph Audit Pipeline, FAISS Store & React UI

Implementation of **Part 1**, **Part 2**, **Part 3**, and **Part 4** of the Docket architecture. See [SYSTEM_DESIGN.md](docs/SYSTEM_DESIGN.md) for the complete architecture, data model, LangGraph flow, FAISS RAG design, and API specification.

## Part 1: Backend API, Data Models & Core Services

- **Backend API & RBAC** (`FastAPI`, JWT auth, role guards for `employee`, `reviewer`, and `admin`)
- **Relational Data Models** (`SQLAlchemy` supporting PostgreSQL and local SQLite fallback)
- **Core Services**: `ClaimService`, `DocumentService`, `ReviewService`, `PolicyService` (**FAISS** replacing ChromaDB), `RuleService`, `NotificationService`, and append-only `AuditService`

## Part 2: Async Worker, LangGraph Orchestrator & Parallel Audit Agents

- **Background Worker** ([runner.py](backend/app/worker/runner.py)): Redis / in-memory queue consumer with bounded retries and dead-letter queue (`DLQ`) routing
- **LangGraph Orchestrator** ([graph.py](backend/app/workflow/graph.py)): Checkpointed `StateGraph` performing S3/local document retrieval, OCR extraction (`pypdf`, text, and Tesseract when installed), field normalization, `ExtractedData` persistence, and **Extraction Quality Gate** routing
- **Parallel Audit Agents**: Deterministic Validation ([validation_agent.py](backend/app/agents/validation_agent.py)), Duplicate Detection ([duplicate_agent.py](backend/app/agents/duplicate_agent.py)), Policy Intelligence RAG ([policy_rag_agent.py](backend/app/agents/policy_rag_agent.py)), and Audit Synthesis ([synthesis_agent.py](backend/app/agents/synthesis_agent.py))

## Part 3: Policy Knowledge Base Ingestion

- **Extraction & Chunking**: Page-preserving extraction for `.pdf`, `.docx`, `.md`, and `.txt` ([extractor.py](backend/app/ingestion/extractor.py)), section-aware chunking ([chunker.py](backend/app/ingestion/chunker.py)), automated candidate rule extraction ([rule_extractor.py](backend/app/ingestion/rule_extractor.py)), and FAISS indexing pipeline ([pipeline.py](backend/app/ingestion/pipeline.py))

## Part 4: Presentation Layer (`frontend/`)

- **React + TypeScript SPA** (`Vite`):
  - **Claim Submission & Status** ([ClaimsPage.tsx](frontend/src/pages/ClaimsPage.tsx)): submit claims with line items and receipt uploads, run audits, perform manual corrections, view findings/citations, and track status notifications
  - **Audit Findings & Review Queue** ([ReviewQueuePage.tsx](frontend/src/pages/ReviewQueuePage.tsx)): Finance Reviewer queue, validation/duplicate/RAG evidence panel, Approve/Reject/Clarify/Escalate actions, queue drain trigger, and append-only audit trail
  - **Policy Management** ([PolicyManagementPage.tsx](frontend/src/pages/PolicyManagementPage.tsx)): upload & ingest policies into FAISS, test semantic search, review/verify extracted rules, and provision RBAC users

## Quickstart

> **Environment config (optional)**: Copy `.env.example` to `.env` if you want to customize settings (`Copy-Item .env.example .env` in PowerShell, or `cp .env.example .env` on macOS/Linux). By default, Docket runs locally with SQLite (`./data/docket.db`), local disk storage (`./data/s3`), in-memory queues, FAISS (`./data/faiss/policies.index`), and deterministic fallback adapters.

### Backend (from repo root)

```powershell
uv sync
.\.venv\Scripts\Activate.ps1
python -m pytest -v
python -m uvicorn backend.app.main:app --reload
```

> **Notes**:
>
> - In Command Prompt (`cmd.exe`), activate with `.venv\Scripts\activate.bat`; on macOS/Linux, use `source .venv/bin/activate`.
> - If you prefer not to activate `.venv`, prefix commands with `uv run` (e.g., `uv run python -m pytest -v` and `uv run python -m uvicorn backend.app.main:app --reload`).
> - Using `python -m ...` invokes the virtual environment's Python interpreter directly and avoids Windows script-wrapper path errors (`uv trampoline failed to canonicalize script path`) if `.venv` was moved or copied.

- Backend API runs on `http://127.0.0.1:8000` (OpenAPI docs at `http://127.0.0.1:8000/docs`, health check at `http://127.0.0.1:8000/api/v1/health`).

### Standalone Worker (optional, Redis mode only)

With the default `QUEUE_BACKEND=memory`, jobs are drained inside the API process via the UI or `POST /api/v1/claims/{claim_id}/process`, `POST /api/v1/worker/drain`, and `POST /api/v1/worker/drain-policies`. When `QUEUE_BACKEND=redis` is enabled in `.env`, run the worker in a separate terminal from the repo root:

```powershell
.\.venv\Scripts\Activate.ps1
python -m backend.app.worker.runner
```

(Or `uv run python -m backend.app.worker.runner` without activating `.venv`.)

### Frontend (in a separate terminal)

```powershell
cd frontend
npm install
npm test
npm run typecheck
npm run build
npm run dev
```

Frontend dev server runs on `http://localhost:5173` and proxies `/api/*` to `http://127.0.0.1:8000`.
