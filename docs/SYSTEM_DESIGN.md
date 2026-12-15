# Docket — Comprehensive System Design

> **Scope:** Authoritative system design specification for the current Docket Expense Compliance & Audit system. Cross-references [ARCHITECTURE.md](ARCHITECTURE.md) (LangGraph workflow & multi-agent internals), [DESIGN.md](DESIGN.md) (frontend UX & design tokens), [FEATURES.md](FEATURES.md) (feature integration matrix), and [TARGETS.md](TARGETS.md) (accuracy, latency & security targets).

---

## 1. System Scope, Actors & Component Boundaries

Docket is an AI-assisted expense claim compliance, policy auditing, and Human-in-the-Loop (HITL) review platform built as a decoupled React SPA and FastAPI backend backed by a 13-node LangGraph auditing pipeline, SQLAlchemy ORM persistence (27 tables), FAISS vector search, and local/S3 object storage.

### 1.1 System Actors

| Actor / Role | Primary Responsibilities | Core Workflows |
| :--- | :--- | :--- |
| **`employee`** | Submits expense claims, uploads receipt/invoice evidence, responds to clarification requests, participates in claim chat | Claim creation, document upload/deletion before final decision, clarification reply, claim tracking |
| **`reviewer`** | Operates the audit review queue, resolves manual extraction corrections, issues HITL decisions (`approve`, `reject`, `request_clarification`, `escalate`), verifies extracted policy rules, inspects audit ledger & insights | Review queue triage, batch approval, manual correction, rule verification, evaluation triggers |
| **`admin`** | Bootstraps initial admin/provisioned users, manages policy corpus lifecycle (upload, ingest, activate, deactivate, delete), manages ops jobs/DLQ, configures chaos failure simulation, drains async workers | Policy & rule administration, user provisioning, worker drain, ops & failure simulation |

### 1.2 Container & Module Boundaries

| Layer | Location | Responsibility |
| :--- | :--- | :--- |
| **HTTP API & SSE Layer** | [`backend/app/factory.py`](../backend/app/factory.py), [`backend/app/api/v1/router.py`](../backend/app/api/v1/router.py) | FastAPI app factory (`create_app`), dependency injection (`AppContainer`), `X-Request-ID` tracing, unified error envelope, CORS, rate limiting, REST + SSE endpoints |
| **Service Layer** | [`backend/app/services/`](../backend/app/services/claim_service.py) | Business logic, idempotency enforcement, state transitions (`_ALLOWED_DECISION_TRANSITIONS`), audit chain writes, policy chunk/FAISS orchestration |
| **Agentic Pipeline** | [`backend/app/workflow/graph.py`](../backend/app/workflow/graph.py), [`backend/app/workflow/router.py`](../backend/app/workflow/router.py), [`backend/app/agents/tools.py`](../backend/app/agents/tools.py) | 13-node LangGraph execution graph, 7 typed tools, deterministic `ROUTING_TABLE` (`R1`–`R7`) |
| **Adapters & Utilities** | [`backend/app/adapters/`](../backend/app/adapters/llm_resilience.py), [`backend/app/utils/`](../backend/app/utils/gst.py) | 3-tier OCR + watermark check, `LocalObjectStorage`/`S3ObjectStorage`, `FaissPolicyVectorStore`, `ResilientLLMProvider`, GSTIN mod-36 validation, 256-bit `dHash` |
| **Worker & Metrics** | [`backend/app/worker/runner.py`](../backend/app/worker/runner.py), [`backend/app/core/metrics.py`](../backend/app/core/metrics.py) | Async `ClaimWorker` job/policy-ingestion draining, DLQ retry, Prometheus telemetry |
| **Persistence Layer** | [`backend/app/db/models.py`](../backend/app/db/models.py), [`alembic/versions/`](../alembic/versions/0001_initial_schema.py) | 27 ORM tables across PostgreSQL 16 or SQLite WAL, schema migrations (`0001`–`0003`), immutable `audit_events` triggers |
| **Frontend SPA** | [`frontend/src/api/openapi.json`](../frontend/src/api/openapi.json), [`frontend/src/api/features.ts`](../frontend/src/api/features.ts) | React 19 SPA with ports/adapters architecture, OpenAPI -> Zod runtime contracts, TanStack Router/Query, MSW mock mode |

```mermaid
flowchart LR
    U["Web Browser (React 19 SPA)"] -->|HTTPS / REST + SSE| API["FastAPI /api/v1 (AppContainer)"]
    API --> AUTH["JWT Auth & RateLimiterService"]
    API --> SVC["Domain Services (Claim, Review, Policy, Rule, Document, Audit, Chaos)"]
    SVC --> DB[("PostgreSQL 16 / SQLite WAL (27 Tables)")]
    SVC --> OBJ["Object Storage (Local or S3)"]
    SVC --> IDX["FAISS Index (IndexIDMap2 / IndexFlatIP)"]
    SVC --> Q["jobs / failed_jobs Queue"]
    W["ClaimWorker (Async / Drain)"] --> Q
    W --> LG["13-Node LangGraph Audit Engine"]
    LG --> TOOLS["7 Typed Agent Tools"]
    TOOLS --> OCR["3-Tier OCR & Watermark Guard"]
    TOOLS --> IDX
    TOOLS --> LLM["ResilientLLMProvider (3-Tier Fallback / OpenAI / Gemini / Groq)"]
```

---

## 2. End-to-End Request & Processing Sequence Flows

### 2.1 Claim Submission, Async Processing & HITL Decision

```mermaid
sequenceDiagram
    autonumber
    actor Emp as Employee
    participant API as FastAPI (/api/v1)
    participant Svc as ClaimService / DocumentService
    participant Obj as Storage Adapter
    participant DB as Database
    participant W as ClaimWorker & LangGraph
    actor Rev as Reviewer

    Emp->>API: POST /api/v1/claims (Idempotency-Key)
    API->>Svc: Validate payload, currency, category & idempotency key
    Svc->>DB: Insert claim (status=submitted), line items, audit_event
    API-->>Emp: 201 Created (ClaimSummary)

    Emp->>API: POST /api/v1/claims/{claim_id}/documents
    API->>Svc: Check extension, 10MB limit, magic bytes, script tags
    Svc->>Obj: Store binary artifact
    Svc->>DB: Compute SHA-256 & 256-bit dHash; insert claim_documents
    API-->>Emp: 201 Created

    Emp->>API: POST /api/v1/claims/{claim_id}/process (or queued worker drain)
    API->>DB: Enqueue JobRecord
    W->>DB: Lock job & transition claim -> processing
    W->>W: Execute 13-node LangGraph (Ingest -> OCR -> GST/Totals -> Dedup -> Policy RAG -> Compliance -> Route)
    W->>DB: Persist extracted_data, extracted_fields, duplicate_matches, agent_findings, agent_runs, workflow_events
    W->>DB: Evaluate R1-R7 -> compliant | needs_information | non_compliant | escalated | needs_manual_correction
    W-->>API: Publish live progress via SSE (/claims/{id}/stream)

    Rev->>API: GET /api/v1/reviews/queue
    API-->>Rev: Claims in REVIEW_QUEUE_STATUSES
    Rev->>API: POST /api/v1/reviews/claims/{claim_id}/decision
    API->>Svc: Check _ALLOWED_DECISION_TRANSITIONS
    Svc->>DB: Insert review_decision, update claim status, append audit_event, notify employee
    API-->>Rev: Updated claim & decision record
```

### 2.2 Quality-Gate Manual Correction & Clarification Roundtrip

```mermaid
sequenceDiagram
    autonumber
    participant W as LangGraph Quality Gate
    participant DB as Database
    participant API as FastAPI (/api/v1)
    actor Rev as Reviewer
    actor Emp as Employee

    alt Low OCR quality / extraction gap
        W->>DB: Set claim.status = needs_manual_correction
        Rev->>API: POST /api/v1/reviews/claims/{claim_id}/manual-correction
        API->>DB: Save corrected extracted_fields & append audit_event
        API->>W: POST /api/v1/claims/{claim_id}/resume
        W->>DB: Re-run downstream validation & R1-R7 routing
    else Reviewer requests clarification
        Rev->>API: POST /api/v1/reviews/claims/{claim_id}/decision (action=request_clarification)
        API->>DB: Set status = clarification_requested; insert clarification row & notification
        Emp->>API: POST /api/v1/claims/{claim_id}/clarification-reply
        API->>DB: Persist reply & message in chat_threads / chat_messages
        Rev->>API: POST /api/v1/reviews/claims/{claim_id}/decision (approve | reject | escalate)
        API->>DB: Finalize decision & append audit_event
    end
```

### 2.3 Policy Document Upload, Ingestion & Hybrid Indexing

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Admin / Policy Manager
    participant API as FastAPI (/api/v1)
    participant PolSvc as PolicyService / RuleService
    participant Obj as Storage Adapter
    participant DB as Database
    participant FAISS as FaissPolicyVectorStore

    Admin->>API: POST /api/v1/policies (file upload + metadata)
    API->>PolSvc: Validate extension/size/magic-bytes
    PolSvc->>Obj: Store raw policy artifact
    PolSvc->>DB: Insert policies + policy_versions
    API-->>Admin: 201 Created

    Admin->>API: POST /api/v1/policies/{policy_id}/ingest (or /worker/drain-policies)
    PolSvc->>Obj: Read policy bytes
    PolSvc->>PolSvc: Parse text, split chunks, extract structured policy_rules
    PolSvc->>FAISS: Embed chunks & upsert into IndexIDMap2(IndexFlatIP)
    PolSvc->>DB: Persist policy_chunks, extracted policy_rules, version status
    API-->>Admin: Ingestion complete

    Note over Admin,FAISS: Lifecycle actions: /deactivate (excludes chunks via IDSelectorBatch), /activate (restores visibility), DELETE /policies/{policy_id} (removes policy & unblocked re-upload)
```

---

## 3. Data Model & Database Design

All persistence models reside in [`backend/app/db/models.py`](../backend/app/db/models.py) and are managed via Alembic migrations ([`0001_initial_schema.py`](../alembic/versions/0001_initial_schema.py) through [`0003_dhash_gst_watermark_audit_fields.py`](../alembic/versions/0003_dhash_gst_watermark_audit_fields.py)). The schema comprises **27 tables** across 6 domains, using `Numeric(14, 2)` for monetary amounts to eliminate binary floating-point rounding drift.

### 3.1 Complete Table Inventory (27 Tables)

| Domain | Tables | Purpose & Key Design Invariants |
| :--- | :--- | :--- |
| **1. Identity & Idempotency** | `users`, `refresh_tokens`, `idempotency_keys` | Role-tagged user accounts (`employee`, `reviewer`, `admin`), revocable refresh tokens, and request key deduplication for safe retries (`POST /api/v1/claims`). |
| **2. Claims, Evidence & Extraction** | `claims`, `claim_line_items`, `claim_documents`, `extracted_data`, `extracted_fields`, `duplicate_matches` | Core claim header (`Numeric(14, 2)` totals, currency, category, status), itemized lines, uploaded documents (`SHA-256` + 256-bit `image_dhash` + `document_status`), normalized extraction payloads (`vendor_gstin`, `buyer_gstin` added in migration `0003`), per-field confidence/overrides, and candidate duplicate pairs. |
| **3. Agent Execution & Telemetry** | `agent_findings`, `agent_runs`, `workflow_events` | Structured compliance/anomaly findings (`matched_rule_id` added in migration `0003`), per-agent token/latency execution records, and ordered workflow trace events streamed over SSE. |
| **4. HITL Review & Claim Chat** | `review_decisions`, `clarifications`, `chat_threads`, `chat_messages` | Immutable human audit decisions (`approve`, `reject`, `request_clarification`, `escalate`), clarification prompts/responses, and persistent claim-scoped AI/user chat history. |
| **5. Policy Corpus & Notifications** | `policies`, `policy_versions`, `policy_chunks`, `policy_rules`, `notifications` | Versioned policy PDFs/docs, chunk text + vector IDs for FAISS `IndexIDMap2`, verifiable structured rules (`verify`, `PATCH`, `DELETE`), and user notifications. |
| **6. Audit Ledger, Ops, FX & Evals** | `audit_events`, `jobs`, `failed_jobs`, `evaluation_runs`, `evaluation_cases`, `fx_rates` | Append-only hash-chained `audit_events` (`ondelete="RESTRICT"` on `claims.id`), async job queue + DLQ, benchmark evaluation runs/cases, and currency FX conversion rates. |

### 3.2 Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ refresh_tokens : "owns"
    users ||--o{ claims : "submits"
    users ||--o{ review_decisions : "decides"
    users ||--o{ notifications : "receives"

    claims ||--o{ claim_line_items : "contains"
    claims ||--o{ claim_documents : "attaches"
    claims ||--o{ extracted_data : "yields"
    extracted_data ||--o{ extracted_fields : "breaks_into"
    claims ||--o{ duplicate_matches : "flags"
    claims ||--o{ agent_findings : "accumulates"
    claims ||--o{ agent_runs : "executes"
    claims ||--o{ workflow_events : "emits"
    claims ||--o{ review_decisions : "receives"
    claims ||--o{ clarifications : "tracks"
    claims ||--o{ chat_threads : "hosts"
    chat_threads ||--o{ chat_messages : "contains"
    claims ||--o{ audit_events : "logs (RESTRICT)"

    policies ||--o{ policy_versions : "versions"
    policies ||--o{ policy_chunks : "chunks"
    policies ||--o{ policy_rules : "extracts"
    policy_rules ||--o{ agent_findings : "cites (matched_rule_id)"

    evaluation_runs ||--o{ evaluation_cases : "evaluates"
```

### 3.3 Append-Only Audit Ledger & Migration Highlights

1. **Database-Level Immutability ([`0001_initial_schema.py`](../alembic/versions/0001_initial_schema.py)):**
   - **PostgreSQL:** Installs trigger `trg_audit_events_immutable` blocking `UPDATE` and `DELETE`, combined with `REVOKE UPDATE, DELETE` privileges on `audit_events`.
   - **SQLite:** Installs triggers `trg_audit_events_prevent_update` and `trg_audit_events_prevent_delete` raising an abort error on mutation attempts.
   - **Referential Protection:** `audit_events.claim_id` enforces `ondelete="RESTRICT"` so historical claims anchored in the audit ledger cannot be silently cascade-deleted.
2. **Fraud, Tax & Citation Columns ([`0003_dhash_gst_watermark_audit_fields.py`](../alembic/versions/0003_dhash_gst_watermark_audit_fields.py)):** Adds `image_dhash`, `document_status`, `vendor_gstin`, `buyer_gstin`, and `matched_rule_id` for perceptual duplicate matching, watermark classification, Indian GST validation, and verifiable rule traceability.

---

## 4. State Machines & Lifecycle Transitions

### 4.1 Claim Status State Machine (`ClaimStatus`)

Transitions between initial submission, automated LangGraph routing (`R1`–`R7` in [`backend/app/workflow/router.py`](../backend/app/workflow/router.py)), and HITL review actions (`_ALLOWED_DECISION_TRANSITIONS` in [`backend/app/services/review_service.py`](../backend/app/services/review_service.py)) strictly follow the state machine below:

```mermaid
stateDiagram-v2
    [*] --> submitted : POST /claims
    submitted --> processing : process / worker drain
    processing --> needs_manual_correction : Low OCR / extraction quality gate
    processing --> compliant : Route R1-R7 (clean)
    processing --> needs_information : Route R1-R7 (missing evidence)
    processing --> non_compliant : Route R1-R7 (policy violation)
    processing --> escalated : Route R1-R7 (high risk / threshold)

    needs_manual_correction --> processing : manual-correction + /resume
    needs_manual_correction --> clarification_requested : request_clarification
    needs_manual_correction --> escalated : escalate
    needs_manual_correction --> rejected : reject

    state "Queue Outcomes (compliant / needs_information / non_compliant / escalated)" as QO
    QO --> approved : approve
    QO --> rejected : reject
    QO --> clarification_requested : request_clarification
    QO --> escalated : escalate

    clarification_requested --> approved : approve
    clarification_requested --> rejected : reject
    clarification_requested --> escalated : escalate

    approved --> [*]
    rejected --> [*]
```

- **`REVIEW_QUEUE_STATUSES`**: `needs_manual_correction`, `compliant`, `needs_information`, `non_compliant`, `escalated`.
- **`TERMINAL_CLAIM_STATUSES`**: `approved`, `rejected` (further review transitions and document deletions are disallowed).

### 4.2 Policy, Rule & Job Lifecycles

- **Policy Lifecycle (`policies` / `policy_versions`):**
  - Upload (`POST /api/v1/policies`) -> Ingest & FAISS embed (`POST /api/v1/policies/{policy_id}/ingest` or `/worker/drain-policies`) -> Active retrieval (`POST /api/v1/policies/search` / RAG tool).
  - Deactivation (`POST /api/v1/policies/{policy_id}/deactivate`) marks policy inactive and hides vectors cleanly via FAISS `IDSelectorBatch` without destroying history; Reactivation (`POST /api/v1/policies/{policy_id}/activate`) restores search visibility; Deletion (`DELETE /api/v1/policies/{policy_id}`) removes policy artifacts/records so the same file can be cleaned up or re-submitted.
- **Policy Rules Lifecycle (`policy_rules`):** Rules created manually or extracted during ingestion can be listed (`GET /api/v1/rules`), edited (`PATCH /api/v1/rules/{rule_id}`), verified by reviewers (`POST /api/v1/rules/{rule_id}/verify`), or deleted (`DELETE /api/v1/rules/{rule_id}`).
- **Worker Jobs & DLQ (`jobs` / `failed_jobs`):** Enqueued jobs are drained asynchronously by `ClaimWorker` (`POST /api/v1/worker/drain`, `POST /api/v1/worker/drain-policies`). Exhausted or chaos-faulted jobs move to `failed_jobs` and can be inspected (`GET /api/v1/ops/jobs`) and requeued (`POST /api/v1/ops/jobs/{job_id}/retry`).

---

## 5. Complete REST & SSE API Catalog (`/api/v1`)

Verified against [`frontend/src/api/openapi.json`](../frontend/src/api/openapi.json) (**52 OpenAPI paths / 59 operations**, plus `/api/v1/metrics` excluded from OpenAPI schema). Note: Interactive Swagger/OpenAPI endpoints (`/docs`, `/redoc`, `/openapi.json`) are automatically disabled when `ENVIRONMENT=production`.

### 5.1 Health & Observability

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Liveness probe | Lightweight process health check |
| `GET` | `/api/v1/healthz` | Liveness probe (k8s alias) | Identical liveness semantics |
| `GET` | `/api/v1/ready` | Readiness probe | Verifies DB/runtime dependency readiness |
| `GET` | `/api/v1/readyz` | Readiness probe (k8s alias) | Identical readiness semantics |
| `GET` | `/api/v1/metrics` | Prometheus metrics scrape | `include_in_schema=False`; text exposition |

### 5.2 Authentication & User Management

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Register new user account | Issues initial credentials |
| `POST` | `/api/v1/auth/login` | Password authentication | Returns short-lived JWT + `refresh_tokens` pair |
| `POST` | `/api/v1/auth/refresh` | Refresh access token | Rotates/validates stored refresh token |
| `POST` | `/api/v1/auth/logout` | Revoke session refresh token | Invalidates active refresh token |
| `GET` | `/api/v1/auth/me` | Current user profile | Returns authenticated user identity & role |
| `GET` | `/api/v1/auth/bootstrap-status` | Check initial admin bootstrap state | Indicates whether first admin exists |
| `POST` | `/api/v1/auth/bootstrap-admin` | Create initial admin account | Only succeeds before bootstrap completes |
| `POST` | `/api/v1/auth/users` | Admin user provisioning | Creates users with explicit role assignment |

### 5.3 Claims, Documents, Streaming & Chat

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/claims` | Submit expense claim | Supports `Idempotency-Key` (`idempotency_keys`) |
| `GET` | `/api/v1/claims` | List claims | Filtered/paginated claim summaries |
| `GET` | `/api/v1/claims/{claim_id}` | Get full claim detail | Includes line items, documents, extractions, findings |
| `GET` | `/api/v1/claims/{claim_id}/findings` | Get agent findings | Structured findings with rule citations |
| `GET` | `/api/v1/claims/{claim_id}/trace` | Get workflow trace | Ordered `agent_runs` + `workflow_events` |
| `GET` | `/api/v1/claims/{claim_id}/stream` | Stream workflow events | Server-Sent Events (`text/event-stream`) |
| `POST` | `/api/v1/claims/{claim_id}/process` | Trigger claim audit pipeline | Enqueues or runs 13-node LangGraph audit |
| `POST` | `/api/v1/claims/{claim_id}/resume` | Resume paused claim pipeline | Resumes after manual correction / interrupt |
| `POST` | `/api/v1/claims/{claim_id}/clarification-reply` | Submit employee clarification reply | Updates `clarifications` & `chat_messages` |
| `GET` | `/api/v1/claims/{claim_id}/chat` | Fetch claim chat thread | Returns persisted Q&A history |
| `POST` | `/api/v1/claims/{claim_id}/chat` | Send chat prompt on claim | Policy/claim-aware assistant turn |
| `POST` | `/api/v1/claims/{claim_id}/documents` | Upload claim receipt/document | Enforces extension, 10 MB, magic-byte & script checks |
| `GET` | `/api/v1/documents/{document_id}` | Download/stream stored document | Reads artifact via `LocalObjectStorage` / `S3ObjectStorage` |
| `DELETE` | `/api/v1/claims/{claim_id}/documents/{document_id}` | Delete uploaded claim document | Removes unfinalized evidence artifact & record |

### 5.4 Review Queue & HITL Decisions

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/reviews/queue` | Fetch pending review queue | Filters claims in `REVIEW_QUEUE_STATUSES` |
| `POST` | `/api/v1/reviews/claims/{claim_id}/decision` | Submit HITL review decision | Validates `_ALLOWED_DECISION_TRANSITIONS` |
| `POST` | `/api/v1/reviews/batch-approve` | Batch approve eligible claims | Atomic per-claim validation & audit logging |
| `POST` | `/api/v1/reviews/claims/{claim_id}/manual-correction` | Submit OCR/field overrides | Updates `extracted_fields` for quality-gate resume |
| `GET` | `/api/v1/reviews/claims/{claim_id}/decisions` | List decision history | Chronological reviewer actions for a claim |

### 5.5 Policies & Policy Rules

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/policies` | Upload new policy document | Validates file, stores artifact & version record |
| `GET` | `/api/v1/policies` | List policies | Returns policy catalog and active/inactive state |
| `GET` | `/api/v1/policies/{policy_id}` | Get policy details | Includes version metadata, chunks & rules count |
| `DELETE` | `/api/v1/policies/{policy_id}` | Delete policy & stored artifact | Cleans DB/storage so policy PDF can be re-uploaded |
| `POST` | `/api/v1/policies/{policy_id}/chunks` | Upsert manual policy chunks | Embeds & indexes chunks into FAISS |
| `POST` | `/api/v1/policies/search` | Hybrid policy vector search | FAISS `IndexIDMap2` + `IDSelectorBatch` + lexical/clause fusion |
| `POST` | `/api/v1/policies/{policy_id}/ingest` | Parse & ingest policy file | Chunks text, embeds into FAISS & extracts `policy_rules` |
| `POST` | `/api/v1/policies/{policy_id}/deactivate` | Deactivate policy | Excludes inactive policy chunks from search |
| `POST` | `/api/v1/policies/{policy_id}/activate` | Reactivate policy | Restores policy chunks into active retrieval |
| `POST` | `/api/v1/rules` | Create policy rule | Adds structured compliance rule |
| `GET` | `/api/v1/rules` | List policy rules | Filterable rule repository |
| `PATCH` | `/api/v1/rules/{rule_id}` | Update rule fields/thresholds | Modifies rule definition |
| `DELETE` | `/api/v1/rules/{rule_id}` | Delete policy rule | Removes rule record |
| `POST` | `/api/v1/rules/{rule_id}/verify` | Mark rule verified | Reviewer sign-off for AI-extracted rules |

### 5.6 Notifications, Audit, Insights, Ops & Worker Control

| Method | Path | Purpose | Notes |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/notifications` | List user notifications | Unread/read feed for current user |
| `POST` | `/api/v1/notifications/{notification_id}/read` | Mark notification read | Updates read timestamp |
| `GET` | `/api/v1/audit/events` | Query audit ledger | Paginated/filtered append-only `audit_events` |
| `GET` | `/api/v1/audit/verify` | Verify hash chain integrity | Validates cryptographic links across `audit_events` |
| `GET` | `/api/v1/audit/export.csv` | Export audit events CSV | Streamed compliance export |
| `GET` | `/api/v1/insights` | Compliance analytics & KPIs | Aggregates pass/escalation/cost metrics |
| `POST` | `/api/v1/insights/evaluations/run` | Run benchmark evaluation suite | Persists `evaluation_runs` & `evaluation_cases` |
| `GET` | `/api/v1/ops/jobs` | Inspect queued/failed jobs | Shows `jobs` & `failed_jobs` DLQ entries |
| `POST` | `/api/v1/ops/jobs/{job_id}/retry` | Retry failed job from DLQ | Moves job back to runnable queue |
| `GET` | `/api/v1/ops/failure-simulation` | Read chaos toggle state | Current synthetic failure-injection config |
| `PUT` | `/api/v1/ops/failure-simulation` | Update chaos toggles | Controlled resilience/DLQ testing |
| `GET` | `/api/v1/ops/agent-metrics` | Agent execution telemetry | Latency, errors, and token summaries |
| `POST` | `/api/v1/worker/drain` | Drain claim processing queue | Synchronously drains pending claim jobs |
| `POST` | `/api/v1/worker/drain-policies` | Drain policy ingestion queue | Synchronously drains pending policy ingestion jobs |

---

## 6. Security, Upload Hardening & Audit Controls

1. **Authentication & Session Lifecycle:** Short-lived bearer JWTs paired with database-persisted `refresh_tokens` supporting rotation and explicit revocation on `/auth/logout`. Initial administrative provisioning is guarded by `/auth/bootstrap-status` and `/auth/bootstrap-admin`.
2. **Request Tracing, Rate Limiting & Error Envelope:**
   - Every HTTP response carries an `X-Request-ID` header propagated through logs and unified error envelopes (`create_app` in [`backend/app/factory.py`](../backend/app/factory.py)).
   - Endpoint abuse protection is enforced via `RateLimiterService` ([`backend/app/core/rate_limit.py`](../backend/app/core/rate_limit.py)).
3. **Upload Hardening (`ALLOWED_EXTENSIONS` & Payload Inspection):**
   - Strictly accepts `.pdf`, `.png`, `.jpg`, `.jpeg`, `.docx`, `.txt`, and `.md` up to `MAX_UPLOAD_SIZE_BYTES = 10485760` (**10 MB**).
   - Performs magic-byte file signature checks and blocks active script tags/payloads before storage or OCR ingestion.
4. **Tamper-Evident Audit Trail:** Application-level hash chaining backed by PostgreSQL triggers (`trg_audit_events_immutable` + `REVOKE UPDATE, DELETE`) / SQLite prevent-triggers and `ondelete="RESTRICT"` foreign keys, exposed for verification via `GET /api/v1/audit/verify` and CSV export via `GET /api/v1/audit/export.csv`.

---

## 7. Infrastructure Adapters, Retrieval, LLM Resilience & Worker Design

1. **Object Storage ([`backend/app/adapters/storage.py`](../backend/app/adapters/storage.py)):** Abstracted behind a single storage port with `LocalObjectStorage` (dev/local filesystem) and `S3ObjectStorage` (object store deployment).
2. **3-Tier OCR, Watermarks, GST & Fraud Fingerprinting:**
   - **OCR ([`backend/app/adapters/ocr.py`](../backend/app/adapters/ocr.py)):** 3-tier extraction fallback paired with watermark detection rules classifying suspicious `document_status`.
   - **Tax Validation ([`backend/app/utils/gst.py`](../backend/app/utils/gst.py)):** Indian GSTIN mod-36 checksum validation plus CGST/SGST/IGST arithmetic breakup verification.
   - **Perceptual Deduplication ([`backend/app/utils/image_hash.py`](../backend/app/utils/image_hash.py)):** Computes 256-bit `dHash` alongside SHA-256 hashes to detect near-duplicate/cropped/recompressed receipts in `duplicate_matches`.
3. **Hybrid Policy RAG ([`backend/app/adapters/vector_store.py`](../backend/app/adapters/vector_store.py)):**
   - `FaissPolicyVectorStore` wraps `IndexIDMap2(IndexFlatIP)` so chunk IDs map deterministically to DB primary keys.
   - `IDSelectorBatch` filters searches in-memory to **active** policies only.
   - Retrieval fuses semantic vector similarity, lexical overlap, and clause matching using:
     $$\text{Score} = 0.72 \cdot \text{cosine} + 0.28 \cdot \text{lexical} + 0.20 \cdot \text{clause\_bonus}$$
4. **3-Tier `ResilientLLMProvider` ([`backend/app/adapters/llm_resilience.py`](../backend/app/adapters/llm_resilience.py)):** Chains deterministic/local `fallback`, `openai`, `gemini`, and `groq` providers using `resolve_openai_compatible_base_url`, shielding LangGraph nodes against transient provider outages or rate limits.
5. **13-Node LangGraph & 7 Typed Tools ([`backend/app/workflow/graph.py`](../backend/app/workflow/graph.py), [`backend/app/agents/tools.py`](../backend/app/agents/tools.py)):** Executes bounded agent tool calls (`fetch_from_s3`, `ocr_extract`, `compute_totals`, `lookup_rules`, `search_fingerprints`, `retrieve_policy`, `verify_citation`) and resolves final triage via deterministic rules `R1`–`R7` in `evaluate_routing_table`.
6. **Worker & Observability ([`backend/app/worker/runner.py`](../backend/app/worker/runner.py), [`backend/app/core/metrics.py`](../backend/app/core/metrics.py)):** `ClaimWorker` drains queued claim and policy jobs with dead-letter recovery (`failed_jobs`) and exports Prometheus metrics on `/api/v1/metrics`.

---

## 8. Frontend System Architecture

- **Ports & Adapters (`frontend/src/api/`):** UI components depend on typed repository ports backed either by the real HTTP/SSE adapter or an in-browser MSW mock implementation, enabling deterministic local development and contract testing without altering UI logic.
- **OpenAPI -> Zod Contract Pipeline:** [`frontend/src/api/openapi.json`](../frontend/src/api/openapi.json) serves as the single contract source validated by Zod schemas (`test_contracts_zod.py` & frontend contract tests).
- **Automated Feature Sync:** [`frontend/src/api/features.ts`](../frontend/src/api/features.ts) feeds [`frontend/scripts/generate-docs.ts`](../frontend/scripts/generate-docs.ts) to keep [FEATURES.md](FEATURES.md) synchronized with implemented frontend/backend capabilities.
- **Routing, State & UX:** TanStack Router for type-safe navigation, TanStack Query for cache invalidation/SSE hydration, and keyboard-first triage shortcuts documented in [DESIGN.md](DESIGN.md).

---

## 9. Configuration & Environment Reference

All runtime configuration is validated at startup by `Settings` in [`backend/app/core/config.py`](../backend/app/core/config.py).

| Category | Key `Settings` / `.env` Fields | Validated Values / Behavior |
| :--- | :--- | :--- |
| **Environment & HTTP** | `ENVIRONMENT`, `CORS_ORIGINS`, rate limit settings | `production` mode disables `/docs`, `/redoc`, and `/openapi.json` and enforces strict production settings validators. |
| **Persistence & Storage** | `DATABASE_URL`, storage backend config (local root / S3 bucket credentials) | PostgreSQL 16 (e.g., Supabase) or SQLite WAL; `LocalObjectStorage` vs `S3ObjectStorage`. |
| **Domain Whitelists** | `allowed_categories`, `supported_currencies` | **Categories:** `meals`, `lodging`, `travel`, `airfare`, `ground_transport`, `office_supplies`, `software`, `training`, `client_entertainment`, `telecom`, `other`.<br>**Currencies:** `INR`, `USD`, `EUR`, `GBP`, `SGD`, `AED`, `CAD`, `AUD`. |
| **OCR & Extraction** | `ocr_backend`, watermark / quality-gate thresholds | Configures 3-tier OCR adapter selection and extraction quality thresholds triggering `needs_manual_correction`. |
| **3-Tier LLM Routing** | `llm_*` tier config (`fallback`, `openai`, `gemini`, `groq`), base URLs, API keys, model names | Ordered fallback resolution via `resolve_openai_compatible_base_url` feeding `ResilientLLMProvider`. |
| **Vector Index** | FAISS index path & embedding configuration | Local FAISS index storage synchronized with `policy_chunks` IDs. |
