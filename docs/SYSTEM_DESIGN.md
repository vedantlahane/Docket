# Docket — System Design Documentation (Current Implementation)

> **Scope**: This document describes the **currently implemented** Docket system across **Parts 1–4**, along with the local `.env` configuration and empty **Part 5** `deploy/` folder skeleton.

---

## 1. Executive Summary & Implemented Scope

Docket is an automated expense-claim audit and policy-compliance platform combining deterministic financial checks, duplicate detection, **FAISS**-backed Retrieval-Augmented Generation (RAG), a checkpointed **LangGraph** orchestration pipeline, and human-in-the-loop (HITL) finance review.

### Current Implementation Status

| Layer / Part | Status | Summary of Implementation |
| --- | --- | --- |
| **Part 1: Backend API & Core Services** | Implemented | FastAPI REST API (34 endpoints), PBKDF2 + HS256 JWT auth, RBAC (`employee`, `reviewer`, `admin`), SQLAlchemy 2.x ORM (SQLite/PostgreSQL), local/S3 storage, memory/Redis queue & cache, **FAISS** vector store, append-only audit ledger, notifications |
| **Part 2: Async Worker & LangGraph Pipeline** | Implemented | Checkpointed `StateGraph` (`MemorySaver`), document retrieval, hybrid OCR (`pypdf`, text, optional `tesseract`), Extraction Quality Gate, parallel Validation / Duplicate / Policy RAG agents, Pydantic Synthesis & consistency guard, bounded retries + DLQ |
| **Part 3: Policy Knowledge Base Ingestion** | Implemented | Page-preserving `.pdf` / `.docx` / `.md` / `.txt` extractor, section-aware chunker, FAISS vector indexing, sentence-level numeric cap/receipt/approval rule extractor (`is_verified=False` drafts), Admin verification workflow |
| **Part 4: React + TypeScript Web App** | Implemented | Vite + React 18 + TypeScript SPA (`AuthPage`, `ClaimsPage`, `ReviewQueuePage`, `PolicyManagementPage`), typed API client, Vitest specs & Vite production bundle |
| **Part 5: Containerization & AWS Deployment** | Folder skeleton only | Empty directories created under `deploy/` (`docker/`, `nginx/`, `aws/`, `backups/`); Dockerfiles, Compose, Nginx config, and AWS scripts are not yet written |

> **Architecture Deviations from Original Diagram**:
> - **ChromaDB replaced with FAISS**: Policy chunk vectors use `faiss.IndexIDMap2(faiss.IndexFlatIP)` persisted to disk rather than ChromaDB.
> - **Local-first adapters**: SQLite, local disk object storage, in-memory queue/cache, `LocalHashEmbeddingProvider`, and `DeterministicFallbackLLMProvider` run out of the box without Docker or external API keys, while PostgreSQL, AWS S3, Redis, OpenAI, and Gemini adapters are selectable via `.env`.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Actors["1. Users & RBAC Roles"]
        EMP["Employee (Submitter)"]
        REV["Finance Reviewer"]
        ADM["Policy Administrator"]
    end

    subgraph Frontend["2. Presentation Layer (React + TypeScript / Vite)"]
        AUTH_UI["AuthPage<br/>Sign In / Register / Bootstrap Admin"]
        CLAIM_UI["ClaimsPage<br/>Submit Claims, Docs, Manual Correction, Notifications"]
        REVIEW_UI["ReviewQueuePage<br/>Queue, Findings, Citations, Decisions, Audit Log"]
        POLICY_UI["PolicyManagementPage<br/>Upload, Ingest, FAISS Search, Rules, User Provisioning"]
    end

    EMP --> CLAIM_UI
    REV --> REVIEW_UI
    ADM --> POLICY_UI

    subgraph API["3. Backend API Layer (FastAPI)"]
        ROUTER["/api/v1/* Routers + JWT Auth + RBAC Guards"]
        SVCS["Domain Services<br/>AuthService · ClaimService · DocumentService<br/>ReviewService · PolicyService · RuleService<br/>NotificationService · AuditService"]
        ROUTER --> SVCS
    end

    Frontend -->|"/api/v1 (Vite Proxy / CORS)"| ROUTER

    subgraph Storage["4. Data, Queue & Vector Storage"]
        DB[("SQLite (dev) / PostgreSQL (prod)<br/>12 Relational Tables")]
        OBJ[("Local Disk (./data/s3) or AWS S3<br/>Claim Docs & Policy Files")]
        Q[("In-Memory or Redis<br/>claim_processing · policy_ingestion · dlq · TTL cache")]
        FAISS[("FAISS IndexIDMap2(IndexFlatIP)<br/>./data/faiss/policies.index")]
    end

    SVCS --> DB
    SVCS --> OBJ
    SVCS --> Q
    SVCS --> FAISS

    subgraph Processing["5. Async Worker, LangGraph & Policy Ingestion"]
        WORKER["ClaimWorker<br/>Bounded Retries (3) + DLQ"]
        LG["ClaimWorkflowOrchestrator<br/>LangGraph StateGraph + MemorySaver"]
        INGEST["PolicyIngestionPipeline<br/>Extract -> Section Chunk -> FAISS -> Draft Rules"]
        WORKER --> LG
        WORKER --> INGEST
    end

    Q --> WORKER
    LG --> DB
    LG --> OBJ
    LG --> FAISS
    INGEST --> DB
    INGEST --> OBJ
    INGEST --> FAISS
```

---

## 3. Repository Structure

```text
.
├── .env / .env.example          # Environment configuration (loaded by Pydantic Settings)
├── pyproject.toml               # Python 3.11+ package dependencies and pytest config
├── README.md                    # Setup and quickstart instructions
├── docs/
│   └── SYSTEM_DESIGN.md         # Current implementation system design (this document)
├── backend/
│   └── app/
│       ├── main.py              # ASGI entrypoint exposing `app`
│       ├── factory.py           # `AppContainer`, `build_runtime_container`, `create_app`
│       ├── core/                # `config.py`, `security.py`, `logging.py`, `exceptions.py`
│       ├── db/                  # `base.py`, `session.py`, `models.py` (12 ORM tables)
│       ├── schemas/             # Pydantic v2 request/response contracts
│       ├── adapters/            # `storage.py`, `queue.py`, `embeddings.py`, `vector_store.py`, `ocr.py`, `llm.py`
│       ├── services/            # Business logic services (Auth, Claim, Document, Review, Policy, Rule, Notification, Audit)
│       ├── agents/              # `validation_agent.py`, `duplicate_agent.py`, `policy_rag_agent.py`, `synthesis_agent.py`
│       ├── workflow/            # `graph.py` (`ClaimWorkflowOrchestrator`)
│       ├── ingestion/           # `extractor.py`, `chunker.py`, `rule_extractor.py`, `pipeline.py`
│       ├── worker/              # `runner.py` (`ClaimWorker` + CLI worker loop)
│       └── api/                 # `deps.py` + `v1/` routers (`auth`, `claims`, `documents`, `reviews`, `policies`, `rules`, `notifications`, `audit`, `worker`, `health`)
├── frontend/
│   ├── package.json             # React 18, Vite 6, TypeScript 5.7, Vitest 2
│   ├── vite.config.ts           # Dev server (:5173) + `/api` proxy to :8000
│   ├── vitest.config.ts         # JSDOM test configuration
│   └── src/
│       ├── api/client.ts        # Typed `docketApi` fetch client + `ApiError`
│       ├── types/api.ts         # TypeScript interfaces matching Pydantic schemas
│       ├── context/AuthContext.tsx
│       ├── components/          # `Navbar.tsx`, `StatusBadge.tsx`, `ClaimDetailPanel.tsx`
│       ├── pages/               # `AuthPage.tsx`, `ClaimsPage.tsx`, `ReviewQueuePage.tsx`, `PolicyManagementPage.tsx`
│       └── __tests__/App.test.tsx
├── tests/                       # 8 pytest suites (28 backend tests)
└── deploy/                      # Empty Part 5 folder skeleton (`docker/`, `nginx/`, `aws/`, `backups/`)
```

---

## 4. Security, Authentication & RBAC

Implemented in [security.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/core/security.py), [auth_service.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/services/auth_service.py), and [deps.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/api/deps.py):

- **Password Hashing**: PBKDF2-HMAC-SHA256 (`200,000` iterations, random 16-byte salt) verified with constant-time `hmac.compare_digest`. Minimum password length is 8 characters.
- **Token Authentication**: Compact HS256 JWT tokens signed with `SECRET_KEY` containing `sub` (user UUID), `role`, `iat`, and `exp` (default `60` minutes). Extracted via `HTTPBearer(auto_error=False)` and validated in `get_current_user` (missing/expired/invalid tokens raise `401 AuthenticationError`).
- **Role-Based Access Control (`UserRole`)**:
  - `employee`: Self-registers at `POST /api/v1/auth/register` (privileged roles rejected with `403`). Can submit/view only their own claims, upload/download their own documents, submit manual corrections when clarification/correction is requested, trigger initial processing on `submitted` claims, read policies/verified rules, and manage their own notifications.
  - `reviewer`: Can view all claims, view the Finance Review Queue, inspect audit events, drain claim queues, download claim documents, and submit review decisions (`approve`, `reject`, `request_clarification`, `escalate`).
  - `admin`: All reviewer permissions plus policy upload, FAISS chunk indexing, policy ingestion/deactivation, policy queue draining, structured rule CRUD/verification, and provisioning users of any role (`POST /api/v1/auth/users`).
- **One-Time Admin Bootstrap**: `POST /api/v1/auth/bootstrap-admin` creates the initial `admin` account only when `count(users where role='admin') == 0`, returning `403` thereafter.
- **CORS**: Configured in `create_app` via `Settings.cors_origins` (defaulting to `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:3000`).

---

## 5. Data Model & Storage Layer

### 5.1 Relational Schema (12 SQLAlchemy Tables)

Defined in [models.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/db/models.py) using dialect-agnostic `Uuid(as_uuid=True)`, `Numeric(12, 2)`, and `JSON` types (supporting both SQLite with `PRAGMA foreign_keys=ON` and PostgreSQL via `psycopg`):

```mermaid
erDiagram
    users ||--o{ claims : submits
    users ||--o{ review_decisions : decides
    users ||--o{ policies : uploads
    users ||--o{ notifications : receives
    claims ||--o{ claim_line_items : contains
    claims ||--o{ claim_documents : attaches
    claims ||--o{ extracted_data : records
    claims ||--o{ agent_findings : produces
    claims ||--o{ review_decisions : tracks
    claims ||--o{ audit_events : logs
    claims ||--o{ notifications : triggers
    policies ||--o{ policy_chunks : splits_into
    policies ||--o{ policy_rules : defines
```

| Table | Key Columns & Purpose |
| --- | --- |
| `users` | `id`, `email` (unique), `full_name`, `role`, `password_hash`, `is_active`, `created_at` |
| `claims` | `id`, `claim_number` (unique), `submitter_id`, `idempotency_key` (`UniqueConstraint("submitter_id", "idempotency_key")`), `status`, `risk_level`, `vendor_name`, `invoice_number`, `invoice_date`, `currency`, `subtotal`, `tax_amount`, `total_amount`, `category`, `description`, `fingerprint` (SHA-256), `created_at`, `updated_at` |
| `claim_line_items` | `id`, `claim_id` (FK cascade), `description`, `quantity`, `unit_price`, `amount`, `category` |
| `claim_documents` | `id`, `claim_id` (FK cascade), `filename`, `content_type`, `size_bytes`, `sha256_checksum`, `storage_key` (unique), `document_type` |
| `extracted_data` | `id`, `claim_id`, `document_id`, `raw_text`, `normalized_payload` (JSON), `confidence_score`, `missing_fields` (JSON), `passed_quality_gate` |
| `agent_findings` | `id`, `claim_id`, `agent_type` (`validation` / `duplicate` / `policy_rag` / `synthesis`), `severity`, `rule_code`, `title`, `explanation`, `citations` (JSON), `structured_output` (JSON) |
| `review_decisions` | `id`, `claim_id`, `reviewer_id`, `action`, `previous_status`, `new_status`, `notes`, `corrected_fields` (JSON) |
| `audit_events` | Append-only ledger (`id`, `claim_id`, `actor_id`, `actor_type`, `event_type`, `payload` JSON, `created_at`) — no update/delete methods exposed |
| `policies` | `id`, `title`, `category`, `version` (`UniqueConstraint("title", "version")`), `effective_date`, `is_active`, `status`, `storage_key`, `filename`, `sha256_checksum`, `uploaded_by` |
| `policy_chunks` | `id`, `policy_id`, `faiss_index_id` (unique `BigInteger`), `version`, `category`, `effective_date`, `section`, `page_number`, `chunk_index`, `content`, `metadata_json` |
| `policy_rules` | `id`, `policy_id`, `rule_code` (unique), `name`, `category`, `max_amount`, `currency`, `requires_receipt_over`, `approval_role_required`, `effective_date`, `is_verified`, `is_active`, `conditions_json` |
| `notifications` | `id`, `recipient_id`, `claim_id`, `event_type`, `message`, `is_read`, `created_at` |

### 5.2 Infrastructure Adapters

- **Object Storage** ([storage.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/adapters/storage.py)):
  - [`validate_and_prepare_upload`](file:///c:/Users/Admin/Desktop/Docket/backend/app/adapters/storage.py#L16-L46) enforces non-empty files, `MAX_UPLOAD_SIZE_BYTES` (default 10 MB), allowed extensions (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.docx`, `.txt`, `.md`), filename sanitization, and SHA-256 checksums.
  - `LocalObjectStorage` persists under `LOCAL_STORAGE_DIR` with `is_relative_to` path-traversal rejection; `S3ObjectStorage` wraps `boto3.client("s3")`.
- **Queue & Cache** ([queue.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/adapters/queue.py)):
  - `InMemoryQueueBackend` (thread-safe `deque` + monotonic TTL dict cache) and `RedisQueueBackend` (`LPUSH`/`RPOP`, `SETEX`/`GET`, `PING`) managing `claim_processing_queue`, `policy_ingestion_queue`, and `dead_letter_queue`.
- **FAISS Vector Store & Embeddings** ([vector_store.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/adapters/vector_store.py), [embeddings.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/adapters/embeddings.py)):
  - `FaissPolicyVectorStore` wraps `faiss.IndexIDMap2(faiss.IndexFlatIP(dimension))` (cosine similarity over L2-normalized `float32` vectors) guarded by a `threading.RLock` and persisted atomically via `.tmp` + `os.replace`.
  - Chunk UUIDs map deterministically to non-negative 63-bit signed integers via `blake2b` (`chunk_uuid_to_faiss_id`), compatible with SQLite `INTEGER`, PostgreSQL `BIGINT`, and FAISS `int64`.
  - **Pre-filtered Search (100% Recall)**: `PolicyService.search_policies` queries SQLite/PostgreSQL first for active chunks matching `category`, `version`, and `effective_date <= effective_on`, then passes exact `allowed_ids` into `faiss.SearchParameters(sel=faiss.IDSelectorBatch(...))` rather than relying on heuristic oversampling.
  - `LocalHashEmbeddingProvider` (default `384` dimensions) hashes word unigrams, bigrams, and character trigrams via `blake2b` into L2-normalized vectors locally without external embedding APIs.

---

## 6. Claim Processing & LangGraph Orchestration

### 6.1 LangGraph Workflow Graph

Implemented in [`ClaimWorkflowOrchestrator`](file:///c:/Users/Admin/Desktop/Docket/backend/app/workflow/graph.py#L135-L609) using `StateGraph(ClaimWorkflowState)` compiled with `MemorySaver`:

```mermaid
flowchart TD
    START([START]) --> FETCH["retrieve_documents<br/>Load claim & fetch S3/local bytes into transient doc_cache"]
    FETCH --> OCR["ocr_extract<br/>HybridOcrAdapter (plain text / pypdf / optional tesseract)"]
    OCR --> NORM["normalize_and_check_confidence<br/>Enrich missing claim fields, recompute fingerprint, save ExtractedData"]
    NORM --> GATE{"Quality Gate<br/>Required fields present &<br/>(readable or human-corrected)?"}

    GATE -->|"No"| MANUAL["route_manual_correction<br/>Status: needs_manual_correction<br/>Notify employee"]
    MANUAL --> END1([END])

    GATE -->|"Yes"| FAN["start_parallel_analysis"]
    FAN --> VAL["validation_agent<br/>Own DB Session"]
    FAN --> DUP["duplicate_agent<br/>Own DB Session"]
    FAN --> RAG["policy_rag_agent<br/>Own DB Session + FAISS + LLM"]

    VAL --> SYN["audit_synthesis<br/>Pydantic AuditSynthesisOutput +<br/>Rule Consistency Check + Persist AgentFinding"]
    DUP --> SYN
    RAG --> SYN
    SYN --> END2([END])
```

**Design Highlights**:
- **Transient Binary Handling**: `retrieve_documents` stores raw file bytes in a per-run `configurable.doc_cache` dictionary so large invoice files are not serialized into LangGraph checkpoints.
- **Thread-Safe Parallel Fan-Out**: Each parallel agent (`validation_agent`, `duplicate_agent`, `policy_rag_agent`) opens its own short-lived read-only SQLAlchemy `Session` from `session_factory` inside LangGraph's parallel super-step, preventing cross-thread `Session` sharing or SQLite write-lock contention.
- **Quality Gate Loop Prevention**: If a prior `ReviewDecision(action="manual_correction")` exists on the claim and all required fields (`vendor_name`, `invoice_date`, `total_amount > 0`, `category`, `currency`) are now populated, `normalize_and_check_confidence` allows the claim past the Quality Gate even if an older scanned image had low OCR confidence.

### 6.2 Parallel Audit Agents & Synthesis Consistency

1. **Deterministic Validation Agent** ([validation_agent.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/agents/validation_agent.py)):
   - Validates required fields (`vendor_name`, `invoice_number`, `invoice_date`, 3-letter `currency`, `category`, `total_amount > 0`).
   - Recalculates line-item sums vs subtotal/base and `subtotal + tax_amount` vs `total_amount` (`$0.02` rounding tolerance).
   - Flags future invoice dates (`VIOLATION`) and invoices older than `90` days (`WARNING`).
   - Queries verified structured rules (`RuleService.lookup_active_rules(..., verified_only=True)`) matching `category`, `currency`, and `effective_date <= invoice_date` to enforce `max_amount` (`VIOLATION`) and `requires_receipt_over` when `documents_count == 0` (`MISSING_RECEIPT` warning).
2. **Duplicate Detection Agent** ([duplicate_agent.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/agents/duplicate_agent.py)):
   - Scans non-rejected claims for exact SHA-256 fingerprint or normalized `(vendor_name, invoice_number)` matches (`EXACT_DUPLICATE_CLAIM`, `CRITICAL`).
   - Scans claims within `2%` amount difference and `±3` days of invoice date using `difflib.SequenceMatcher` (`vendor_sim >= 0.85` or `vendor_sim >= 0.65 and inv_sim >= 0.80`) (`FUZZY_DUPLICATE_CANDIDATE`, `WARNING`).
3. **Policy Intelligence Agent (RAG)** ([policy_rag_agent.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/agents/policy_rag_agent.py)):
   - Builds a contextual query from category, vendor, total, description, and line items; searches FAISS (`top_k=5` within category, broadening across all active policies if `< 2` hits), loads verified structured rules, and calls `LLMProvider.analyze_policy_compliance` (`DeterministicFallbackLLMProvider`, `OpenAICompatibleLLMProvider`, or `GeminiLLMProvider`) returning Pydantic-validated findings with policy/section/page citations.
4. **Audit Synthesis & Consistency Guard** ([synthesis_agent.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/agents/synthesis_agent.py)):
   - Validates `AuditSynthesisOutput` via Pydantic and enforces deterministic override rules:
     - `CRITICAL` / `EXACT_DUPLICATE_CLAIM` forces `escalated` (`RiskLevel.CRITICAL`).
     - Any `VIOLATION` prevents routing as `compliant` or `needs_information` (overrides to `non_compliant` and sets `has_rule_conflict=True`).
     - Any `WARNING` / `MISSING_RECEIPT` prevents routing as `compliant` (overrides to `needs_information`).

### 6.3 Claim Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> submitted: POST /claims (idempotent)
    submitted --> processing: Worker / POST /process
    processing --> needs_manual_correction: Quality Gate Failed
    needs_manual_correction --> submitted: Manual Correction (requeue=true)

    processing --> compliant: Audit Synthesis (Low Risk)
    processing --> needs_information: Audit Synthesis (Warnings / Missing Receipt)
    processing --> non_compliant: Audit Synthesis (Violations)
    processing --> escalated: Audit Synthesis (Critical / Exact Duplicate)

    compliant --> approved: Reviewer Approve
    compliant --> rejected: Reviewer Reject
    needs_information --> approved: Reviewer Approve
    needs_information --> rejected: Reviewer Reject
    needs_information --> clarification_requested: Request Clarification
    non_compliant --> approved: Reviewer Approve
    non_compliant --> rejected: Reviewer Reject
    non_compliant --> escalated: Reviewer Escalate
    non_compliant --> clarification_requested: Request Clarification
    escalated --> approved: Reviewer Approve
    escalated --> rejected: Reviewer Reject
    clarification_requested --> submitted: Manual Correction (requeue=true)
    clarification_requested --> approved: Reviewer Approve
    clarification_requested --> rejected: Reviewer Reject
```

*(Claims in terminal `approved` or `rejected` status reject further decisions or re-processing with `409 InvalidStateTransitionError`.)*

---

## 7. Policy Knowledge Base Ingestion (Part 3)

Implemented in [extractor.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/ingestion/extractor.py), [chunker.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/ingestion/chunker.py), [rule_extractor.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/ingestion/rule_extractor.py), and [pipeline.py](file:///c:/Users/Admin/Desktop/Docket/backend/app/ingestion/pipeline.py):

1. **Upload & Queue**: Admin uploads policy via `POST /api/v1/policies` → validated & saved to S3/local storage → `Policy(status="uploaded")` persisted → job queued on `policy_ingestion_queue`.
2. **Page-Preserving Extraction**:
   - `.pdf` via `pypdf.PdfReader` (1-indexed page numbers)
   - `.docx` via `python-docx` preserving body order across headings (`Heading 1..4` normalized to Markdown `#`), paragraphs, tables (`|`-delimited rows), and Word page breaks
   - `.md` / `.txt` (supporting `\f` page breaks)
3. **Section-Aware Chunking**: Detects Markdown `#` headings, numbered headings (`3.1 Hotel Caps`), and ALL-CAPS headings; splits oversized sections cleanly at paragraph/sentence/word boundaries (`max_chars=900`, `overlap_chars=120`) while preserving `section` and `page_number` metadata.
4. **FAISS Indexing**: Embeds `"{section}\n{content}"`, replaces any previous chunks for that `policy_id` in FAISS + `policy_chunks`, and marks `Policy.status = "indexed"`.
5. **Automated Candidate Rule Extraction**: Splits each chunk into sentences/lines, infers expense category (`lodging`, `meals`, `airfare`, `ground_transport`, `software`, `equipment`, or policy default), extracts spend caps (`max_amount`), receipt thresholds (`requires_receipt_over`), and approval roles (`admin` vs `reviewer`), and saves draft `PolicyRule` rows with **`is_verified=False`**.
   - Unverified rules are **not** enforced by agents until an Admin verifies them (`POST /api/v1/rules/{rule_id}/verify`).
   - Re-ingesting a policy replaces unverified auto-extracted rules while preserving Admin-verified rules.

---

## 8. Background Worker, Reliability & Observability

Implemented in [`ClaimWorker`](file:///c:/Users/Admin/Desktop/Docket/backend/app/worker/runner.py#L31-L199):

- **Shared Retry & Dead-Letter Queue (DLQ)**:
  - Both claim processing (`claim_processing_queue`) and policy ingestion (`policy_ingestion_queue`) share `_process_queue_job`.
  - [`TransientProcessingError`](file:///c:/Users/Admin/Desktop/Docket/backend/app/core/exceptions.py#L79-L83) (e.g. HTTP 429/5xx or network error from OpenAI/Gemini adapters) increments `_retry_attempt` in the job payload and re-queues up to `max_job_retries` (`3`), recording `*.processing_retry_scheduled` audit events.
  - Exhausted retries, malformed payloads, or unhandled exceptions route to `dead_letter_queue` (`*.processing_failed_dlq`) and mark failed policies `PolicyStatus.FAILED`.
- **Idempotency & Concurrency**:
  - Claim submission deduplicates via `(submitter_id, idempotency_key)` (returning `200` on replay without re-enqueuing).
  - Worker skips missing or terminal claims cleanly (`InvalidStateTransitionError` / `NotFoundError`).
- **Observability**:
  - Single-line JSON structured logging (`JsonFormatter`).
  - `workflow.completed` audit events store `checkpoint_thread_id`, `duration_ms`, aggregated `token_usage`, and node-by-node execution `trace` spans.
  - `GET /api/v1/health` (liveness) and `GET /api/v1/ready` (DB, storage, queue, and FAISS index health + vector count).

---

## 9. Presentation Layer (React + TypeScript)

Implemented under `frontend/src/`:

- **API Integration**: [`docketApi`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/api/client.ts) sends Bearer JWT headers, handles `Idempotency-Key` and `FormData` uploads, downloads document blobs, and surfaces backend `{ error: { code, message } }` payloads via `ApiError`. Vite proxies `/api` to `http://127.0.0.1:8000` in development.
- **Role-Based Views**:
  - [`AuthPage`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/pages/AuthPage.tsx): Sign In, Employee Registration, and one-time Admin Bootstrap tabs.
  - [`ClaimsPage`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/pages/ClaimsPage.tsx): Notification banner with mark-read, Claim Submission form (line items, attachment upload, immediate audit vs queue toggle, idempotency key), Claim History table, Manual Correction form, and [`ClaimDetailPanel`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/components/ClaimDetailPanel.tsx).
  - [`ReviewQueuePage`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/pages/ReviewQueuePage.tsx): Status-filtered Finance Review Queue, `Drain Claim Queue` trigger, `Approve`/`Reject`/`Request Clarification`/`Escalate` controls with notes, findings + FAISS citations, and append-only Audit Events table.
  - [`PolicyManagementPage`](file:///c:/Users/Admin/Desktop/Docket/frontend/src/pages/PolicyManagementPage.tsx): Policy upload & immediate FAISS ingestion, `Drain Policy Queue`, FAISS semantic search tester with category/effective-date filters, Structured Policy Rules creation & `Verify & Approve`, and RBAC User Provisioning.

---

## 10. Complete REST API Catalog (`/api/v1`)

| Method | Path | Access / RBAC | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Public | Liveness probe |
| `GET` | `/api/v1/ready` | Public | DB, storage, queue, and FAISS readiness + vector count |
| `POST` | `/api/v1/auth/register` | Public | Register `employee` user (rejects privileged roles) |
| `POST` | `/api/v1/auth/login` | Public | Authenticate credentials and issue JWT bearer token |
| `GET` | `/api/v1/auth/me` | Authenticated | Return current user profile and role |
| `POST` | `/api/v1/auth/bootstrap-admin` | Public (1st admin only) | Provision initial `admin` when no admin exists |
| `POST` | `/api/v1/auth/users` | `admin` | Provision `employee`, `reviewer`, or `admin` user |
| `POST` | `/api/v1/claims` | Authenticated | Submit claim (`Idempotency-Key` deduplicated) & queue job |
| `GET` | `/api/v1/claims` | Authenticated | List claims (owner-scoped for `employee`, all for `reviewer`/`admin`) |
| `GET` | `/api/v1/claims/{claim_id}` | Owner / `reviewer` / `admin` | Get claim detail, line items, documents, and OCR extractions |
| `GET` | `/api/v1/claims/{claim_id}/findings` | Owner / `reviewer` / `admin` | List audit agent findings and policy citations |
| `POST` | `/api/v1/claims/{claim_id}/process` | Owner (`submitted`) / `reviewer` / `admin` | Execute LangGraph audit pipeline synchronously |
| `POST` | `/api/v1/claims/{claim_id}/documents` | Owner / `admin` | Upload validated invoice/receipt document |
| `GET` | `/api/v1/documents/{document_id}` | Claim Owner / `reviewer` / `admin` | Download original uploaded claim document |
| `GET` | `/api/v1/reviews/queue` | `reviewer` / `admin` | List claims awaiting human review or manual correction |
| `POST` | `/api/v1/reviews/claims/{claim_id}/decision` | `reviewer` / `admin` | Approve, Reject, Request Clarification, or Escalate claim |
| `POST` | `/api/v1/reviews/claims/{claim_id}/manual-correction` | Owner (when requested) / `reviewer` / `admin` | Apply corrected claim fields & optionally requeue |
| `GET` | `/api/v1/reviews/claims/{claim_id}/decisions` | Claim Owner / `reviewer` / `admin` | List historical review decisions and manual corrections |
| `POST` | `/api/v1/policies` | `admin` | Upload policy file & queue ingestion |
| `GET` | `/api/v1/policies` | Authenticated | List policy metadata |
| `GET` | `/api/v1/policies/{policy_id}` | Authenticated | Fetch single policy metadata |
| `POST` | `/api/v1/policies/{policy_id}/chunks` | `admin` | Embed & index provided policy chunks into FAISS |
| `POST` | `/api/v1/policies/search` | Authenticated | Filtered FAISS vector search (`category`, `version`, `effective_on`) |
| `POST` | `/api/v1/policies/{policy_id}/ingest` | `admin` | Run extraction, chunking, FAISS indexing & draft rule creation |
| `POST` | `/api/v1/policies/{policy_id}/deactivate` | `admin` | Deactivate policy version |
| `POST` | `/api/v1/rules` | `admin` | Create structured policy limit/receipt/approval rule |
| `GET` | `/api/v1/rules` | Authenticated | Query rules (`policy_id`, `category`, `as_of_date`, `verified_only`, `is_verified`) |
| `PATCH` | `/api/v1/rules/{rule_id}` | `admin` | Update structured rule fields |
| `POST` | `/api/v1/rules/{rule_id}/verify` | `admin` | Verify draft/created rule so agents enforce it |
| `GET` | `/api/v1/notifications` | Authenticated | List current user's claim status notifications |
| `POST` | `/api/v1/notifications/{notification_id}/read` | Notification Owner | Mark notification as read |
| `GET` | `/api/v1/audit/events` | `reviewer` / `admin` | Query append-only audit trail (`claim_id`, `event_type`) |
| `POST` | `/api/v1/worker/drain` | `reviewer` / `admin` | Drain queued claim processing jobs |
| `POST` | `/api/v1/worker/drain-policies` | `admin` | Drain queued policy ingestion jobs |

---

## 11. Configuration, Runtime Modes & Verification

### Configuration (`.env` / `Settings`)
- **Local Single-Process Mode (Active Default in `.env`)**:
  - `DATABASE_URL=sqlite:///./data/docket.db`, `STORAGE_BACKEND=local`, `QUEUE_BACKEND=memory`, `FAISS_INDEX_PATH=./data/faiss/policies.index`, `OCR_BACKEND=auto`, `LLM_PROVIDER=fallback`.
  - Because `QUEUE_BACKEND=memory` resides in the FastAPI process memory, run queued jobs via `POST /api/v1/claims/{id}/process`, `POST /api/v1/worker/drain`, or `POST /api/v1/worker/drain-policies` (or the UI buttons).
- **Multi-Process / Production Mode**:
  - Set `DATABASE_URL=postgresql+psycopg://...`, `STORAGE_BACKEND=s3`, `QUEUE_BACKEND=redis` + `REDIS_URL`, and `LLM_PROVIDER=openai|gemini` + `LLM_API_KEY`.
  - Run standalone worker via `uv run python -m backend.app.worker.runner` alongside `uvicorn backend.app.main:app`.

### Automated Test Coverage (Current Baseline)
- **Backend (`uv run pytest -v`)**: 28 tests across 10 files (`tests/test_adapters.py`, `test_auth_rbac.py`, `test_claims_idempotency_and_documents.py`, `test_reviews_and_notifications.py`, `test_policies_faiss_and_rules.py`, `test_audit_and_health.py`, `test_ocr_and_llm_adapters.py`, `test_langgraph_pipeline.py`, `test_worker_retries_dlq.py`, `test_policy_ingestion.py`). *(Note: `OpenAICompatibleLLMProvider`, `GeminiLLMProvider`, `S3ObjectStorage`, `RedisQueueBackend`, and `Tesseract` binary paths are not live-tested without external services/keys.)*
- **Frontend (`cd frontend && npm test && npm run typecheck && npm run build`)**: 3 Vitest component/integration tests (with mocked `fetch`), strict `tsc --noEmit`, and Vite production bundle build.
