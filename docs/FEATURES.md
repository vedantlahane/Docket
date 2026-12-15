# Docket Frontend–Backend Feature Matrix & Reference

> Auto-generated from `frontend/src/api/features.ts`, `frontend/src/api/openapi.json`, and `frontend/scripts/generate-docs.ts` via `pnpm generate:docs`.

> **Parity Status**: **23 / 23 `REAL`** backend-wired features (zero mock gaps remaining).

---

## 1. Runtime Mode Detection & Mock Overrides

Implemented in [frontend/src/api/features.ts](../frontend/src/api/features.ts) (`getFeatureMode`) and [frontend/src/lib/env.ts](../frontend/src/lib/env.ts):

- **Automatic OpenAPI Parity Check**: Each feature checks whether all of its `requiredEndpoints` exist in [frontend/src/api/openapi.json](../frontend/src/api/openapi.json) (compiled into `OPENAPI_PATHS` via `pnpm generate:docs`).
- **Global Override (`VITE_MOCK_MODE`)**: Setting `VITE_MOCK_MODE=true` (or calling `setRuntimeMockMode(true)`) switches all 23 features to MSW mock handlers ([frontend/src/mocks/handlers.ts](../frontend/src/mocks/handlers.ts)).
- **Per-Feature Override (`VITE_MOCK_*`)**: Any individual feature flag (`true`/`false`) overrides auto-detection for isolated UI/MSW testing.
- **Visual Mock Indicators**: Setting `VITE_SHOW_MOCK_MARKERS=true` renders `MockMarker` badges on any page whose feature is running in `mock` mode.

---

## 2. Feature Integration Summary (23 / 23 `REAL`)

| Section | Feature | Auto-Detected Mode | Env Override | Required Endpoints | Notes |
| --- | --- | --- | --- | --- | --- |
| 5.1 | Login / logout & profile | **REAL** | `VITE_MOCK_AUTH` | `POST /api/v1/auth/login`<br/>`POST /api/v1/auth/register`<br/>`GET /api/v1/auth/me` | JWT bearer auth with rotating httpOnly refresh + CSRF cookies; logout revokes session and clears client state. |
| 5.2 | RBAC (employee, reviewer, admin) | **REAL** | `VITE_MOCK_RBAC` | `POST /api/v1/auth/users` | Server enforces RBAC via require_roles; admin user provisioning exists. |
| 5.3 | Claim submission with document upload | **REAL** | `VITE_MOCK_CLAIM_SUBMIT` | `POST /api/v1/claims`<br/>`POST /api/v1/claims/{claim_id}/documents` | Multipart upload via POST /claims/{id}/documents; no S3 presigned PUT endpoint. |
| 5.4 | Claim list and detail | **REAL** | `VITE_MOCK_CLAIM_LIST_DETAIL` | `GET /api/v1/claims`<br/>`GET /api/v1/claims/{claim_id}`<br/>`GET /api/v1/reviews/queue` | Supports cursor (next_cursor) and offset pagination (limit/offset); per-field bbox is mapped from extracted_fields/normalized_payload. |
| 5.5 | Findings and citations | **REAL** | `VITE_MOCK_CLAIM_FINDINGS` | `GET /api/v1/claims/{claim_id}/findings` | AgentFindingOut includes citations JSON with effective_date, excerpt, cited_span, and in_force_on_claim_date. |
| 5.6 | Document retrieval | **REAL** | `VITE_MOCK_DOCUMENT_RETRIEVAL` | `GET /api/v1/documents/{document_id}` | Streams document bytes with Bearer auth; no presigned download URL. |
| 5.7 | Human decision with reason | **REAL** | `VITE_MOCK_HUMAN_DECISION` | `POST /api/v1/reviews/claims/{claim_id}/decision`<br/>`GET /api/v1/reviews/claims/{claim_id}/decisions` | Supports approve, reject, request_clarification, and escalate with notes. |
| 5.8 | Policy upload, metadata & versions | **REAL** | `VITE_MOCK_POLICY_MANAGEMENT` | `POST /api/v1/policies`<br/>`GET /api/v1/policies`<br/>`GET /api/v1/policies/{policy_id}`<br/>`POST /api/v1/policies/{policy_id}/deactivate` | Policy upload, listing, metadata, version tracking, FAISS search, and deactivation supported. |
| 5.9 | Structured rules lookup & verification | **REAL** | `VITE_MOCK_STRUCTURED_RULES` | `GET /api/v1/rules`<br/>`POST /api/v1/rules`<br/>`PATCH /api/v1/rules/{rule_id}`<br/>`POST /api/v1/rules/{rule_id}/verify` | PATCH updates rules in place instead of creating a new rule version. |
| 5.10 | Audit events | **REAL** | `VITE_MOCK_AUDIT_EVENTS` | `GET /api/v1/audit/events` | Append-only events exist; AuditEventOut exposes prev_hash and hash. |
| 5.11 | Employee notifications | **REAL** | `VITE_MOCK_NOTIFICATIONS` | `GET /api/v1/notifications`<br/>`POST /api/v1/notifications/{notification_id}/read` | Real notification listing and mark-read endpoints exist. |
| 5.12 | Policy ingestion status & rule verify | **REAL** | `VITE_MOCK_POLICY_INGESTION` | `POST /api/v1/policies/{policy_id}/ingest`<br/>`POST /api/v1/worker/drain-policies` | Policy status transitions (uploaded/ingesting/indexed/failed) are real. |
| 5.13 | Live workflow status stream (SSE) | **REAL** | `VITE_MOCK_SSE_STREAM` | `GET /api/v1/claims/{claim_id}/stream` | Real SSE workflow events with Last-Event-ID replay and 15s keepalive. |
| 5.14 | Manual correction + bbox + resume | **REAL** | `VITE_MOCK_MANUAL_CORRECTION_RESUME` | `POST /api/v1/reviews/claims/{claim_id}/manual-correction`<br/>`POST /api/v1/claims/{claim_id}/resume` | Manual field correction persists normalized fields and resumes LangGraph checkpoint. |
| 5.15 | Clarification reply round-trip | **REAL** | `VITE_MOCK_CLARIFICATION_ROUNDTRIP` | `POST /api/v1/claims/{claim_id}/clarification-reply` | Employee text and supporting document reply transitions claim back to review. |
| 5.16 | Policy chat (Why was this flagged?) | **REAL** | `VITE_MOCK_POLICY_CHAT` | `GET /api/v1/claims/{claim_id}/chat`<br/>`POST /api/v1/claims/{claim_id}/chat` | Claim-scoped RAG chat with Postgres windowed memory and verified citations. |
| 5.17 | Workflow trace timeline | **REAL** | `VITE_MOCK_WORKFLOW_TRACE` | `GET /api/v1/claims/{claim_id}/trace` | Per-step AgentRun execution trace with redacted previews for reviewers/admins. |
| 5.18 | Failed jobs list and retry (DLQ) | **REAL** | `VITE_MOCK_FAILED_JOBS_RETRY` | `GET /api/v1/ops/jobs`<br/>`POST /api/v1/ops/jobs/{job_id}/retry` | Worker/DLQ jobs telemetry listing and admin manual job retry. |
| 5.19 | Admin failure simulation switch | **REAL** | `VITE_MOCK_FAILURE_SIMULATION` | `GET /api/v1/ops/failure-simulation`<br/>`PUT /api/v1/ops/failure-simulation` | Ephemeral TTL-scoped admin fault injection with injected=true trace tagging. |
| 5.20 | Insights KPIs & evaluation metrics | **REAL** | `VITE_MOCK_INSIGHTS_METRICS` | `GET /api/v1/insights` | Aggregate audit KPIs, daily flagged series, and evaluation snapshot. |
| 5.21 | Admin evaluation runner | **REAL** | `VITE_MOCK_EVAL_RUNNER` | `POST /api/v1/insights/evaluations/run` | Labeled benchmark evaluation runner persisting EvaluationRun and case metrics. |
| 5.22 | Audit hash chain verification | **REAL** | `VITE_MOCK_AUDIT_CHAIN_VERIFY` | `GET /api/v1/audit/verify` | Append-only SHA-256 hash chain verification across all audit events. |
| 5.23 | Fast-lane batch approval | **REAL** | `VITE_MOCK_FAST_LANE_BATCH` | `POST /api/v1/reviews/batch-approve` | Atomic fast-lane batch approval for compliant claims. |

---

## 3. Detailed Feature Specifications

### 1. Authentication, Sessions & RBAC

#### 5.1 Login / logout & profile (`auth` — **REAL**)
- **Env Override**: `VITE_MOCK_AUTH`
- **RBAC / Access**: Public (`/login`, `/register`, `/bootstrap-status`, `/bootstrap-admin`); Authenticated (`/me`, `/refresh`, `/logout`)
- **UI Surfaces**: `/login` (`LoginPage`), Account menu (`AccountMenuSheet`)
- **Endpoints**: `POST /api/v1/auth/login`, `POST /api/v1/auth/register`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `GET /api/v1/auth/bootstrap-status`, `POST /api/v1/auth/bootstrap-admin`
- **Behavior & Contracts**: Argon2id password hashing (`argon2-cffi`, legacy PBKDF2 verify fallback), HS256 JWT bearer access token in memory (`auth.ts`), rotating `httpOnly` `docket_refresh_token` cookie + double-submit `X-CSRF-Token` (`docket_csrf_token`) with token-family reuse revocation, fixed-window login rate limiting (`10/minute`) + account lockout, and one-time first-admin bootstrap when zero admins exist. Public `/register` is disabled outside `APP_ENV=test` unless `ALLOW_PUBLIC_REGISTRATION=true`.

#### 5.2 RBAC (employee, reviewer, admin) (`rbac` — **REAL**)
- **Env Override**: `VITE_MOCK_RBAC`
- **RBAC / Access**: `admin` (`POST /api/v1/auth/users`); role guards enforced across all routers via `require_roles`
- **UI Surfaces**: `/policies` (`PoliciesPage` -> Create user), `AccountMenuSheet`, `route-guards.tsx`
- **Endpoints**: `POST /api/v1/auth/users`
- **Behavior & Contracts**: Enforces `employee`, `reviewer`, and `admin` roles on both FastAPI dependencies (`require_roles`) and TanStack Router route guards. Admins can provision accounts for any role; employees are restricted to their own claims, documents, notifications, and chat threads.

### 2. Claim Submission, Extraction & Processing

#### 5.3 Claim submission with document upload (`claim_submit` — **REAL**)
- **Env Override**: `VITE_MOCK_CLAIM_SUBMIT`
- **RBAC / Access**: Authenticated (`employee`, `reviewer`, `admin`); document upload restricted to Claim Owner or `admin`
- **UI Surfaces**: `/submit` (`SubmitPage`)
- **Endpoints**: `POST /api/v1/claims`, `POST /api/v1/claims/{claim_id}/documents`, `DELETE /api/v1/claims/{claim_id}/documents/{document_id}`, `POST /api/v1/claims/{claim_id}/process`
- **Behavior & Contracts**: Supports `Idempotency-Key` deduplication per `(submitter_id, idempotency_key)`, line items, `vendor_gstin`/`buyer_gstin`, and optional immediate enqueueing (`enqueue_processing`). Multipart document uploads enforce `MAX_UPLOAD_SIZE_BYTES` (`10 MB`), allowed extensions (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.docx`, `.txt`, `.md`), blocked script/executable magic-byte checks, SHA-256 checksums, and perceptual `image_dhash` calculation (`LocalObjectStorage` or `S3ObjectStorage`). Attachments can be removed prior to final decision (`DocumentPage`), and `submitted` claims expose a `Run audit` action on `ClaimPage`.

#### 5.4 Claim list and detail (`claim_list_detail` — **REAL**)
- **Env Override**: `VITE_MOCK_CLAIM_LIST_DETAIL`
- **RBAC / Access**: Claims list scoped to owner for `employee`, all claims for `reviewer`/`admin`; `/reviews/queue` restricted to `reviewer`/`admin`
- **UI Surfaces**: `/claims` (`ClaimsListPage`), `/claims/$claimId` (`ClaimPage`), `/queue` (`QueuePage`, `QueueFilterSheet`)
- **Endpoints**: `GET /api/v1/claims`, `GET /api/v1/claims/{claim_id}`, `GET /api/v1/reviews/queue`
- **Behavior & Contracts**: Supports both `next_cursor` cursor pagination and `limit`/`offset` pagination, status/category filtering, line items, documents (with `image_dhash` and `document_status`), and extracted field mapping (`extracted_fields` / `normalized_payload` including optional `bbox`).

#### 5.5 Findings and citations (`claim_findings` — **REAL**)
- **Env Override**: `VITE_MOCK_CLAIM_FINDINGS`
- **RBAC / Access**: Claim Owner, `reviewer`, or `admin`
- **UI Surfaces**: `/claims/$claimId` (`ClaimPage`), `/claims/$claimId/evidence` (`EvidencePage`)
- **Endpoints**: `GET /api/v1/claims/{claim_id}/findings`
- **Behavior & Contracts**: Returns structured findings across `validation` (Decimal math, GSTIN checksum/tax breakup, dates, verified `PolicyRule` caps), `duplicate` (SHA-256 hash, exact fingerprint, perceptual `dHash`, `rapidfuzz` similarity with `DuplicateFieldDiff`), `policy_rag` (date-scoped policy citations with `effective_date`, `excerpt`, `cited_span`, `in_force_on_claim_date`), and `synthesis`.

#### 5.6 Document retrieval (`document_retrieval` — **REAL**)
- **Env Override**: `VITE_MOCK_DOCUMENT_RETRIEVAL`
- **RBAC / Access**: Claim Owner, `reviewer`, or `admin`
- **UI Surfaces**: `/claims/$claimId/document` (`DocumentPage`, `PdfPageViewer`), `/claims/$claimId/fix-fields` (`FixFieldsPage`)
- **Endpoints**: `GET /api/v1/documents/{document_id}`
- **Behavior & Contracts**: Streams original uploaded invoice/receipt bytes with Bearer JWT authentication and object-level ownership checks, rendered client-side via `react-pdf`/`pdfjs-dist` and `react-zoom-pan-pinch` with OCR bounding-box overlays.

#### 5.13 Live workflow status stream (SSE) (`sse_stream` — **REAL**)
- **Env Override**: `VITE_MOCK_SSE_STREAM`
- **RBAC / Access**: Claim Owner, `reviewer`, or `admin`
- **UI Surfaces**: `/claims/$claimId` (`ClaimPage` live progress)
- **Endpoints**: `GET /api/v1/claims/{claim_id}/stream`
- **Behavior & Contracts**: Server-Sent Events (`sse-starlette`) streaming `WorkflowEvent` stage transitions (`reading`, `checking`, `deciding`, `quality_gate`, `done`, `error`) and per-agent statuses (`validation`, `duplicate`, `policy_rag`), supporting `Last-Event-ID` replay, `15s` keepalives, and client-side polling fallback (`sse.ts`).

#### 5.14 Manual correction + bbox + resume (`manual_correction_resume` — **REAL**)
- **Env Override**: `VITE_MOCK_MANUAL_CORRECTION_RESUME`
- **RBAC / Access**: Claim Owner (when `needs_manual_correction` / `clarification_requested`), `reviewer`, or `admin`
- **UI Surfaces**: `/claims/$claimId/fix-fields` (`FixFieldsPage`)
- **Endpoints**: `POST /api/v1/claims/{claim_id}/resume`, `POST /api/v1/reviews/claims/{claim_id}/manual-correction`
- **Behavior & Contracts**: Persists corrected claim/extracted fields (`extracted_fields` + `ReviewDecision(action='manual_correction')`) and resumes the paused LangGraph `wait_for_correction` checkpoint directly into `normalize_and_check_confidence` without re-running `retrieve_documents` or `ocr_extract`.

#### 5.17 Workflow trace timeline (`workflow_trace` — **REAL**)
- **Env Override**: `VITE_MOCK_WORKFLOW_TRACE`
- **RBAC / Access**: Claim Owner, `reviewer`, or `admin` (sensitive previews redacted by role)
- **UI Surfaces**: `/claims/$claimId/trace` (`TracePage`)
- **Endpoints**: `GET /api/v1/claims/{claim_id}/trace`
- **Behavior & Contracts**: Returns persistent `AgentRun` execution spans (`agent`, `tool`, `durationMs`, `tokensIn`, `tokensOut`, `costInr`, `model`, `promptVersion`, `usedFallback`, `cacheHit`, `retries`, `injected`, redacted `inputPreview`/`outputPreview`).

### 3. Human Review, Batch Approval & Clarifications

#### 5.7 Human decision with reason (`human_decision` — **REAL**)
- **Env Override**: `VITE_MOCK_HUMAN_DECISION`
- **RBAC / Access**: `reviewer` or `admin` for submitting decisions; Claim Owner, `reviewer`, or `admin` for reading decision history
- **UI Surfaces**: `/claims/$claimId` (`ClaimPage`), `/queue` (`QueuePage`), `PendingUndoBar`
- **Endpoints**: `POST /api/v1/reviews/claims/{claim_id}/decision`, `GET /api/v1/reviews/claims/{claim_id}/decisions`
- **Behavior & Contracts**: Enforces strict claim state-machine transitions for `approve`, `reject`, `request_clarification`, and `escalate` with `client_request_id` idempotency, mandatory notes on flags/rejects/escalations/clarifications, audit logging, and employee notifications.

#### 5.11 Employee notifications (`notifications` — **REAL**)
- **Env Override**: `VITE_MOCK_NOTIFICATIONS`
- **RBAC / Access**: Authenticated (recipient-scoped)
- **UI Surfaces**: `/inbox` (`InboxPage`), `AppShell` unread badge
- **Endpoints**: `GET /api/v1/notifications`, `POST /api/v1/notifications/{notification_id}/read`
- **Behavior & Contracts**: Lists claim status and clarification notifications (`unread_only`, `limit`, `offset`) enriched with `claim_number` and `question`, and marks notifications as read per recipient.

#### 5.15 Clarification reply round-trip (`clarification_roundtrip` — **REAL**)
- **Env Override**: `VITE_MOCK_CLARIFICATION_ROUNDTRIP`
- **RBAC / Access**: Claim Owner (when `clarification_requested`), `reviewer`, or `admin`
- **UI Surfaces**: `/inbox` (`InboxPage`)
- **Endpoints**: `POST /api/v1/claims/{claim_id}/clarification-reply`
- **Behavior & Contracts**: Allows employees to submit a text response (`message`) and optional supporting `documentIds`, persists a `Clarification` record, and transitions/re-queues the claim for a fresh LangGraph audit pass.

#### 5.23 Fast-lane batch approval (`fast_lane_batch` — **REAL**)
- **Env Override**: `VITE_MOCK_FAST_LANE_BATCH`
- **RBAC / Access**: `reviewer` or `admin`
- **UI Surfaces**: `/queue` (`QueuePage`, `FastLaneApproveDialog`)
- **Endpoints**: `POST /api/v1/reviews/batch-approve`
- **Behavior & Contracts**: Atomically approves multiple eligible `compliant` claims in a single transaction, recording individual `ReviewDecision` rows, `AuditEvent` entries, and `Notification` records and returning aggregate `approvedIds` and `totalAmount`.

### 4. Ask-Why Policy Chat

#### 5.16 Policy chat (Why was this flagged?) (`policy_chat` — **REAL**)
- **Env Override**: `VITE_MOCK_POLICY_CHAT`
- **RBAC / Access**: Claim Owner, `reviewer`, or `admin`
- **UI Surfaces**: `/claims/$claimId/ask` (`AskWhyPage`)
- **Endpoints**: `GET /api/v1/claims/{claim_id}/chat`, `POST /api/v1/claims/{claim_id}/chat`
- **Behavior & Contracts**: Claim-scoped RAG Q&A backed by `chat_threads`/`chat_messages` (rolling window of 6 turns + incremental summary), date-scoped FAISS retrieval, active verified `PolicyRule` lookup, SSE token streaming (`?stream=true` `delta`/`done` events with JSON fallback), verified citations, and explicit refusal when policy evidence is absent.

### 5. Policy Knowledge Base & Structured Rules

#### 5.8 Policy upload, metadata & versions (`policy_management` — **REAL**)
- **Env Override**: `VITE_MOCK_POLICY_MANAGEMENT`
- **RBAC / Access**: `admin` for upload/search-admin/deactivation; Authenticated for `GET /policies*` and `POST /policies/search`
- **UI Surfaces**: `/policies` (`PoliciesPage`)
- **Endpoints**: `POST /api/v1/policies`, `GET /api/v1/policies`, `GET /api/v1/policies/{policy_id}`, `POST /api/v1/policies/{policy_id}/chunks`, `POST /api/v1/policies/search`, `POST /api/v1/policies/{policy_id}/deactivate`, `POST /api/v1/policies/{policy_id}/activate`, `DELETE /api/v1/policies/{policy_id}`
- **Behavior & Contracts**: Supports policy file upload (`.pdf`, `.docx`, `.md`, `.txt`), version tracking (`UniqueConstraint('title', 'version')`), deactivate/reactivate, permanent policy deletion (cleaning up FAISS vectors, stored files, and unverified draft rules so the same title+version can be re-uploaded), re-ingestion, and hybrid FAISS + lexical search (`0.72 * cosine + 0.28 * lexical + clause_bonus`) scoped by `category`, `version`, or `effective_on`.

#### 5.9 Structured rules lookup & verification (`structured_rules` — **REAL**)
- **Env Override**: `VITE_MOCK_STRUCTURED_RULES`
- **RBAC / Access**: Authenticated (`GET /api/v1/rules`); `admin` (`POST`, `PATCH`, `POST /verify`)
- **UI Surfaces**: `/policies` (`PoliciesPage` rules table, create, edit-as-new-version, verify)
- **Endpoints**: `GET /api/v1/rules`, `POST /api/v1/rules`, `PATCH /api/v1/rules/{rule_id}`, `POST /api/v1/rules/{rule_id}/verify`, `DELETE /api/v1/rules/{rule_id}`
- **Behavior & Contracts**: Only `is_verified=True` rules are enforced by `validation_agent` and `policy_rag_agent`. While `PATCH /rules/{rule_id}` updates a rule in place (or toggles `is_active`), the UI (`useSaveRuleVersionMutation`) deactivates the prior rule via `PATCH` and creates a new version with the same `ruleCode` and `conditionsJson.supersedes_rule_id` via `POST`, and supports direct rule deactivation/reactivation and deletion (`DELETE /rules/{rule_id}`).

#### 5.12 Policy ingestion status & rule verify (`policy_ingestion` — **REAL**)
- **Env Override**: `VITE_MOCK_POLICY_INGESTION`
- **RBAC / Access**: `admin`
- **UI Surfaces**: `/policies` (`PoliciesPage` multi-stage upload & ingestion status)
- **Endpoints**: `POST /api/v1/policies/{policy_id}/ingest`, `POST /api/v1/worker/drain-policies`
- **Behavior & Contracts**: Runs `PolicyIngestionPipeline` (`uploaded -> ingesting -> indexed | failed`): page-preserving extraction, section-aware chunking (`max_chars=900`, `overlap=120`), FAISS `IndexIDMap2` embedding/indexing, and automatic draft rule extraction (`is_verified=False`) while preserving already-verified rules on re-ingestion.

### 6. Audit Trail, Insights & Operations

#### 5.10 Audit events (`audit_events` — **REAL**)
- **Env Override**: `VITE_MOCK_AUDIT_EVENTS`
- **RBAC / Access**: `reviewer` or `admin`
- **UI Surfaces**: `/log` (`LogPage` -> `AuditTab`)
- **Endpoints**: `GET /api/v1/audit/events`, `GET /api/v1/audit/export.csv`
- **Behavior & Contracts**: Queries append-only `audit_events` (`claim_id`, `event_type`, `limit` up to 200, `offset`, `cursor` + `X-Next-Cursor` header) with `seq`, `prev_hash`, `hash`, `claim_number`, and `actor_name`, plus CSV export for compliance evidence.

#### 5.18 Failed jobs list and retry (DLQ) (`failed_jobs_retry` — **REAL**)
- **Env Override**: `VITE_MOCK_FAILED_JOBS_RETRY`
- **RBAC / Access**: `admin` (`GET /ops/jobs`, `POST /ops/jobs/{id}/retry`, `GET /ops/agent-metrics`); `reviewer`/`admin` (`POST /worker/drain`)
- **UI Surfaces**: `/log?tab=ops` (`LogPage` -> `OpsTab`)
- **Endpoints**: `GET /api/v1/ops/jobs`, `POST /api/v1/ops/jobs/{job_id}/retry`, `GET /api/v1/ops/agent-metrics`, `POST /api/v1/worker/drain`
- **Behavior & Contracts**: Surfaces persisted `JobRecord` and `FailedJob` (DLQ) telemetry (status, attempts, latency, tokens, INR cost, fallback flag, error summary), allows manual admin retry from DLQ, and supports draining queued claim jobs in `QUEUE_BACKEND=memory` mode.

#### 5.19 Admin failure simulation switch (`failure_simulation` — **REAL**)
- **Env Override**: `VITE_MOCK_FAILURE_SIMULATION`
- **RBAC / Access**: `admin`
- **UI Surfaces**: `/log?tab=ops` (`LogPage` -> `OpsTab` chaos switch)
- **Endpoints**: `GET /api/v1/ops/failure-simulation`, `PUT /api/v1/ops/failure-simulation`
- **Behavior & Contracts**: Manages an ephemeral TTL-scoped fault injection switch (`chaos_ttl_seconds = 300`) stored in `QueueBackend` cache (`validation`, `duplicate`, `policy_rag`, `synthesis` / `transient`, `http_500`, `timeout`), blocked in `production` unless `ALLOW_CHAOS_IN_PRODUCTION=true`. Faulted traces are tagged `injected=true` and excluded from evaluation metrics.

#### 5.20 Insights KPIs & evaluation metrics (`insights_metrics` — **REAL**)
- **Env Override**: `VITE_MOCK_INSIGHTS_METRICS`
- **RBAC / Access**: `reviewer` or `admin`
- **UI Surfaces**: `/insights` (`InsightsPage`, `FlaggedRateChart`)
- **Endpoints**: `GET /api/v1/insights`
- **Behavior & Contracts**: Aggregates live claim audit KPIs (total claims, flagged rate, auto-compliant rate, average latency, INR LLM spend), daily flagged time-series (`d3-scale` / `d3-shape`), and the latest persisted `EvaluationRun` metrics snapshot.

#### 5.21 Admin evaluation runner (`eval_runner` — **REAL**)
- **Env Override**: `VITE_MOCK_EVAL_RUNNER`
- **RBAC / Access**: `admin`
- **UI Surfaces**: `/insights` (`InsightsPage` Run evaluation trigger)
- **Endpoints**: `POST /api/v1/insights/evaluations/run`
- **Behavior & Contracts**: Executes the labeled synthetic benchmark runner (`v1` / `ci_small`) server-side, persisting an `EvaluationRun` summary and per-case `EvaluationCase` records (`duplicate_precision`, `duplicate_recall`, `validation_precision`, `policy_violation_f1`, `routing_accuracy`, `retrieval_hit_at_5`, `retrieval_mrr`, `citation_validity_rate`, `hallucination_rate`, `injection_resistance_rate`).

#### 5.22 Audit hash chain verification (`audit_chain_verify` — **REAL**)
- **Env Override**: `VITE_MOCK_AUDIT_CHAIN_VERIFY`
- **RBAC / Access**: `reviewer` or `admin`
- **UI Surfaces**: `/log` (`LogPage` -> `AuditTab` chain verification banner)
- **Endpoints**: `GET /api/v1/audit/verify`
- **Behavior & Contracts**: Recomputes `SHA-256(canonical_json(row_without_hash) + prev_hash)` sequentially across all `audit_events` rows (protected by DB immutability triggers) and reports `{intact, checkedCount, brokenEventId, brokenReason}`.

---

## 4. Additional Platform & Infrastructure Endpoints

Endpoints exposed by the FastAPI backend ([backend/app/api/v1/router.py](../backend/app/api/v1/router.py)) outside the 23 UI feature-flag table:

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Public | Lightweight liveness probe (`status`, `service`) |
| `GET` | `/api/v1/healthz` | Public | Environment-aware liveness probe (`status`, `service`, `environment`) |
| `GET` | `/api/v1/ready` | Public | Core readiness check (DB, storage, queue, FAISS + `faiss_indexed_vectors`) |
| `GET` | `/api/v1/readyz` | Public | Full readiness check including cached primary LLM reachability (`readyz_llm_cache_ttl_seconds`) — consumed by `OpsTab` |
| `GET` | `/api/v1/metrics` | Internal (`include_in_schema=False`) | Prometheus exposition metrics (`METRICS_REGISTRY`) |
| `GET` | `/api/v1/ops/agent-metrics` | `admin` | Per-agent token, latency, fallback, and error rate rollups |
| `POST` | `/api/v1/worker/drain` | `reviewer` / `admin` | Synchronously drain queued claim processing jobs in memory-queue mode |
| `POST` | `/api/v1/policies/{policy_id}/chunks` | `admin` | Directly embed and index pre-chunked policy segments into FAISS |
| `POST` | `/api/v1/policies/search` | Authenticated | Date-scoped hybrid FAISS + lexical policy search (`category`, `version`, `effective_on`) |
| `GET` | `/api/v1/audit/export.csv` | `reviewer` / `admin` | Stream filtered append-only audit events as CSV |
