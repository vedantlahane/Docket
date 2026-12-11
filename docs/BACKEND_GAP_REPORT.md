# Docket Backend Gap Report (`docs/BACKEND_GAP_REPORT.md`)

> **Audit Date**: 2026-12-10  
> **Repository**: Docket (`c:\Users\Admin\Desktop\Docket`)  
> **Baseline Verification**:
> - Backend `pytest -v`: **28 passed in 97.61s** (`tests/` — 10 test files, SQLite + in-memory queue + local storage + FAISS + `DeterministicFallbackLLMProvider` + text/pypdf OCR).
> - Frontend `pnpm --dir frontend typecheck`: **passed** (`tsc --noEmit`, 0 errors).
> - Frontend `pnpm --dir frontend test`: **47 passed** across 9 test files (Vitest + MSW mocks).
> - Live OpenAPI parity: `app.openapi()` exposes **31 paths / 34 operations**, matching [`frontend/src/api/openapi.json`](../frontend/src/api/openapi.json) with zero diff.
> - Local environment binaries missing: `tesseract`, `pdftoppm`, `docker`, `docker-compose`, `ruff`. Present: `uv` (`0.13.7`), `node`, `pnpm`, `mypy`, `alembic` (global).

---

## 1. Repository Inventory (What Actually Exists)

### 1.1 Existing HTTP Routes (`/api/v1`)

Defined in [`backend/app/api/v1/router.py`](../backend/app/api/v1/router.py):

| Method | Path | Handler / Module | RBAC | Verified by Test Run |
| --- | --- | --- | --- | --- |
| `GET` | `/api/v1/health` | [`health.py`](../backend/app/api/v1/health.py) | Public | Yes (`test_audit_and_health.py`) |
| `GET` | `/api/v1/ready` | [`health.py`](../backend/app/api/v1/health.py) | Public | Yes (`test_audit_and_health.py`) |
| `POST` | `/api/v1/auth/register` | [`auth.py`](../backend/app/api/v1/auth.py) | Public (`employee` only) | Yes (`test_auth_rbac.py`) |
| `POST` | `/api/v1/auth/login` | [`auth.py`](../backend/app/api/v1/auth.py) | Public | Yes (`test_auth_rbac.py`) |
| `GET` | `/api/v1/auth/me` | [`auth.py`](../backend/app/api/v1/auth.py) | Authenticated | Yes (`test_auth_rbac.py`) |
| `POST` | `/api/v1/auth/bootstrap-admin` | [`auth.py`](../backend/app/api/v1/auth.py) | Public (1st admin only) | Yes (`test_auth_rbac.py`) |
| `POST` | `/api/v1/auth/users` | [`auth.py`](../backend/app/api/v1/auth.py) | `admin` | Yes (`test_auth_rbac.py`) |
| `POST` | `/api/v1/claims` | [`claims.py`](../backend/app/api/v1/claims.py) | Authenticated | Yes (`test_claims_idempotency_and_documents.py`) |
| `GET` | `/api/v1/claims` | [`claims.py`](../backend/app/api/v1/claims.py) | Owner / `reviewer` / `admin` | Yes (`test_claims_idempotency_and_documents.py`) |
| `GET` | `/api/v1/claims/{claim_id}` | [`claims.py`](../backend/app/api/v1/claims.py) | Owner / `reviewer` / `admin` | Yes (`test_claims_idempotency_and_documents.py`) |
| `GET` | `/api/v1/claims/{claim_id}/findings` | [`claims.py`](../backend/app/api/v1/claims.py) | Owner / `reviewer` / `admin` | Yes (`test_langgraph_pipeline.py`) |
| `POST` | `/api/v1/claims/{claim_id}/process` | [`claims.py`](../backend/app/api/v1/claims.py) | Owner (`submitted`) / `reviewer` / `admin` | Yes (`test_langgraph_pipeline.py`) |
| `POST` | `/api/v1/claims/{claim_id}/documents` | [`documents.py`](../backend/app/api/v1/documents.py) | Owner / `admin` | Yes (`test_claims_idempotency_and_documents.py`) |
| `GET` | `/api/v1/documents/{document_id}` | [`documents.py`](../backend/app/api/v1/documents.py) | Owner / `reviewer` / `admin` | Yes (`test_claims_idempotency_and_documents.py`) |
| `GET` | `/api/v1/reviews/queue` | [`reviews.py`](../backend/app/api/v1/reviews.py) | `reviewer` / `admin` | Yes (`test_reviews_and_notifications.py`) |
| `POST` | `/api/v1/reviews/claims/{claim_id}/decision` | [`reviews.py`](../backend/app/api/v1/reviews.py) | `reviewer` / `admin` | Yes (`test_reviews_and_notifications.py`) |
| `POST` | `/api/v1/reviews/claims/{claim_id}/manual-correction` | [`reviews.py`](../backend/app/api/v1/reviews.py) | Owner (flagged) / `reviewer` / `admin` | Yes (`test_reviews_and_notifications.py`, `test_langgraph_pipeline.py`) |
| `GET` | `/api/v1/reviews/claims/{claim_id}/decisions` | [`reviews.py`](../backend/app/api/v1/reviews.py) | Owner / `reviewer` / `admin` | Partial (route exists; no direct assertion in tests) |
| `POST` | `/api/v1/policies` | [`policies.py`](../backend/app/api/v1/policies.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `GET` | `/api/v1/policies` | [`policies.py`](../backend/app/api/v1/policies.py) | Authenticated | Partial (route exists; not directly exercised in pytest) |
| `GET` | `/api/v1/policies/{policy_id}` | [`policies.py`](../backend/app/api/v1/policies.py) | Authenticated | Partial (route exists; not directly exercised in pytest) |
| `POST` | `/api/v1/policies/{policy_id}/chunks` | [`policies.py`](../backend/app/api/v1/policies.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `POST` | `/api/v1/policies/search` | [`policies.py`](../backend/app/api/v1/policies.py) | Authenticated | Yes (`test_policies_faiss_and_rules.py`) |
| `POST` | `/api/v1/policies/{policy_id}/ingest` | [`policies.py`](../backend/app/api/v1/policies.py) | `admin` | Yes (`test_policy_ingestion.py`) |
| `POST` | `/api/v1/policies/{policy_id}/deactivate` | [`policies.py`](../backend/app/api/v1/policies.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `POST` | `/api/v1/rules` | [`rules.py`](../backend/app/api/v1/rules.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `GET` | `/api/v1/rules` | [`rules.py`](../backend/app/api/v1/rules.py) | Authenticated | Yes (`test_policies_faiss_and_rules.py`, `test_policy_ingestion.py`) |
| `PATCH` | `/api/v1/rules/{rule_id}` | [`rules.py`](../backend/app/api/v1/rules.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `POST` | `/api/v1/rules/{rule_id}/verify` | [`rules.py`](../backend/app/api/v1/rules.py) | `admin` | Yes (`test_policies_faiss_and_rules.py`) |
| `GET` | `/api/v1/notifications` | [`notifications.py`](../backend/app/api/v1/notifications.py) | Authenticated | Yes (`test_reviews_and_notifications.py`) |
| `POST` | `/api/v1/notifications/{notification_id}/read` | [`notifications.py`](../backend/app/api/v1/notifications.py) | Notification Owner | Yes (`test_reviews_and_notifications.py`) |
| `GET` | `/api/v1/audit/events` | [`audit.py`](../backend/app/api/v1/audit.py) | `reviewer` / `admin` | Yes (`test_audit_and_health.py`) |
| `POST` | `/api/v1/worker/drain` | [`worker.py`](../backend/app/api/v1/worker.py) | `reviewer` / `admin` | Yes (`test_langgraph_pipeline.py`) |
| `POST` | `/api/v1/worker/drain-policies` | [`worker.py`](../backend/app/api/v1/worker.py) | `admin` | Yes (`test_policy_ingestion.py`) |

### 1.2 Existing Data Models & Schemas

- **SQLAlchemy ORM Models** ([`backend/app/db/models.py`](../backend/app/db/models.py) — 12 tables via `Base.metadata.create_all`, no Alembic):
  1. `User` (`users`)
  2. `Claim` (`claims`) — `UniqueConstraint("submitter_id", "idempotency_key")`
  3. `ClaimLineItem` (`claim_line_items`)
  4. `ClaimDocument` (`claim_documents`)
  5. `ExtractedData` (`extracted_data`)
  6. `AgentFinding` (`agent_findings`)
  7. `ReviewDecision` (`review_decisions`)
  8. `AuditEvent` (`audit_events`) — no `hash`/`prev_hash` columns, no DB immutability triggers
  9. `Policy` (`policies`) — `UniqueConstraint("title", "version")`
  10. `PolicyChunk` (`policy_chunks`) — `faiss_index_id` unique `BigInteger`
  11. `PolicyRule` (`policy_rules`) — **`rule_code` has `unique=True`, breaking multi-version rule creation**
  12. `Notification` (`notifications`)
- **Pydantic Schemas** (`backend/app/schemas/`):
  `common.py`, `auth.py`, `claim.py`, `review.py`, `policy.py`, `rule.py`, `audit.py`, `workflow.py`.

### 1.3 Existing Agents, Workflow Nodes, Tools & Adapters

- **Agents** (`backend/app/agents/`):
  - `run_validation_agent` ([`validation_agent.py`](../backend/app/agents/validation_agent.py)) — required fields, `Decimal` line-item/subtotal+tax math (`0.02` tolerance), date checks (future / >90d stale), verified `PolicyRule` caps + receipt thresholds.
  - `run_duplicate_agent` ([`duplicate_agent.py`](../backend/app/agents/duplicate_agent.py)) — SHA-256 fingerprint & normalized `(vendor, invoice_number)` exact match + `difflib.SequenceMatcher` fuzzy match (`±2%` amount, `±3` days).
  - `run_policy_rag_agent` ([`policy_rag_agent.py`](../backend/app/agents/policy_rag_agent.py)) — filtered FAISS search (`category`, `effective_on`), fallback broad search, verified `PolicyRule` lookup, `LLMProvider.analyze_policy_compliance`.
  - `run_synthesis_agent` ([`synthesis_agent.py`](../backend/app/agents/synthesis_agent.py)) — `LLMProvider.synthesize_audit` + deterministic severity override guard.
- **LangGraph Workflow** ([`backend/app/workflow/graph.py`](../backend/app/workflow/graph.py)):
  - `ClaimWorkflowOrchestrator` using `StateGraph(ClaimWorkflowState)` + `MemorySaver`.
  - Nodes: `retrieve_documents`, `ocr_extract`, `normalize_and_check_confidence`, `route_manual_correction`, `start_parallel_analysis`, `validation_agent`, `duplicate_agent`, `policy_rag_agent`, `audit_synthesis`.
- **Adapters & Ingestion** (`backend/app/adapters/`, `backend/app/ingestion/`):
  - `LocalObjectStorage` / `S3ObjectStorage` (`storage.py`)
  - `InMemoryQueueBackend` / `RedisQueueBackend` (`queue.py`)
  - `LocalHashEmbeddingProvider` (`embeddings.py`)
  - `FaissPolicyVectorStore` (`vector_store.py`)
  - `HybridOcrAdapter`, `parse_invoice_fields` (`ocr.py`)
  - `DeterministicFallbackLLMProvider`, `OpenAICompatibleLLMProvider`, `GeminiLLMProvider` (`llm.py`)
  - `extract_policy_pages` (`extractor.py`), `chunk_policy_pages` (`chunker.py`), `extract_policy_rules` (`rule_extractor.py`), `PolicyIngestionPipeline` (`pipeline.py`).
  - *Note*: No formal typed tool registry with timeouts/telemetry exists; tools are inline function/adapter calls.

### 1.4 Existing Queue Jobs

Defined in [`backend/app/worker/runner.py`](../backend/app/worker/runner.py) and [`backend/app/core/config.py`](../backend/app/core/config.py):
- `claim_processing_queue` (`docket:claims:processing`): `{"claim_id", "submitter_id", "idempotency_key"}` -> `ClaimWorkflowOrchestrator.run_claim`
- `policy_ingestion_queue` (`docket:policies:ingestion`): `{"policy_id", "storage_key", "version", "category"}` -> `PolicyIngestionPipeline.ingest_policy`
- `dead_letter_queue` (`docket:dlq`): `{"failed_at", "error", "job"}` (JSON envelope pushed on exhausted `TransientProcessingError` retries or unhandled/malformed jobs)

### 1.5 Existing Environment Variables

Defined in [`backend/app/core/config.py`](../backend/app/core/config.py) & [`.env.example`](../.env.example):
`APP_NAME`, `APP_ENV`, `DEBUG`, `API_V1_PREFIX`, `CORS_ORIGINS` (in `Settings` only), `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `DATABASE_URL`, `STORAGE_BACKEND`, `LOCAL_STORAGE_DIR`, `S3_BUCKET_NAME`, `AWS_REGION`, `MAX_UPLOAD_SIZE_BYTES`, `QUEUE_BACKEND`, `REDIS_URL`, `CLAIM_PROCESSING_QUEUE`, `POLICY_INGESTION_QUEUE`, `DEAD_LETTER_QUEUE`, `MAX_JOB_RETRIES` (in `Settings` only), `FAISS_INDEX_PATH`, `EMBEDDING_BACKEND`, `EMBEDDING_DIMENSION`, `OCR_BACKEND`, `MIN_OCR_CONFIDENCE`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_TIMEOUT_SECONDS`.

### 1.6 Existing Docker Services / Deployment Assets

- [`deploy/docker/frontend/Dockerfile`](../deploy/docker/frontend/Dockerfile): Multi-stage `node:22-alpine` -> `nginx:1.27-alpine` static frontend build.
- [`deploy/docker/frontend/nginx.conf`](../deploy/docker/frontend/nginx.conf): Static SPA server on port 80 (no `/api` proxy or TLS).
- [`deploy/docker/frontend/40-docket-config.sh`](../deploy/docker/frontend/40-docket-config.sh): Runtime `window.__DOCKET_CONFIG__` generator.
- **No** `docker-compose.yml`, **no** backend/worker Dockerfile, **no** root nginx TLS reverse proxy, **no** Postgres/Redis/Prometheus/Grafana/Langfuse services, **no** backup/restore scripts, **no** backend CI/CD workflows.

---

## 2. Architecture & Contract Reconciliation Notes (Critical Before Implementation)

1. **FAISS vs ChromaDB**: The specification mentions ChromaDB, whereas the existing repo deliberately replaced ChromaDB with **FAISS** (`faiss-cpu==1.16.1`, `IndexIDMap2(IndexFlatIP)`) as documented in [`docs/SYSTEM_DESIGN.md`](SYSTEM_DESIGN.md) and referenced by [`docs/BACKEND_GAPS.md`](BACKEND_GAPS.md) ("FAISS policy chunks"). Keeping FAISS avoids an extra Chroma server container inside the 8 GB RAM EC2 budget while preserving all existing tests. *(Confirm during Milestone B0 review.)*
2. **Sync SQLAlchemy + `psycopg` + `ClaimWorker` vs `asyncpg` + `arq`**: The working backend uses sync SQLAlchemy 2.1 + `psycopg[binary]==3.3.10` + `RedisQueueBackend`/`ClaimWorker`. `langgraph-checkpoint-postgres` supports sync `PostgresSaver` over `psycopg` natively, avoiding a risky full async rewrite of every service/test while still delivering Postgres durability, job tracking, backoff, timeouts, and graceful shutdown. *(Confirm during Milestone B0 review.)*
3. **Frontend Dual Adapter Contract (`snake_case` mappers vs `camelCase` `BACKEND_GAPS.md`)**:
   - The 12 `REAL` features in [`frontend/src/api/features.ts`](../frontend/src/api/features.ts) call [`frontend/src/api/real/*.ts`](../frontend/src/api/real/) + [`mappers.ts`](../frontend/src/api/real/mappers.ts) (which expect `snake_case` OpenAPI payloads and paper over missing fields with hardcoded defaults like `submitterName: raw.submitter_id.slice(0, 8)`, `bbox: null`, `hash: "unverified"`).
   - The 13 gap endpoints in [`docs/BACKEND_GAPS.md`](BACKEND_GAPS.md) are called directly by [`frontend/src/api/mock/adapters.ts`](../frontend/src/api/mock/adapters.ts) and [`frontend/src/api/sse.ts`](../frontend/src/api/sse.ts) using **camelCase** JSON and strict Zod validation (`additionalProperties: false` in JSON Schema).
   - **Rule**: Implement exact [`docs/BACKEND_GAPS.md`](BACKEND_GAPS.md) shapes (`camelCase` request/response) for the 13 gap endpoints, wire missing fields into existing endpoints (`submitter_name`, `ai_summary`, `verdict`, `bbox`, `hash`/`prev_hash`, `differences`, `effective_date`/`excerpt`/`cited_span`, `claim_number`, `question`, `reviewer_name`), and provide deprecated route aliases where Section 4 names differ from `BACKEND_GAPS.md`.
4. **Auth Transport (Bearer vs Cookies + CSRF)**: [`frontend/src/lib/auth.ts`](../frontend/src/lib/auth.ts) stores `accessToken` in memory and [`frontend/src/api/client.ts`](../frontend/src/api/client.ts) sends `Authorization: Bearer ...`. We must keep returning `access_token` / accepting `Authorization: Bearer` AND additionally support httpOnly `Secure` `SameSite=Strict` cookies + rotating refresh + CSRF + `/auth/logout` + `/auth/refresh` so existing frontend auth does not break.
5. **Broken Rule Versioning Bug (`BROKEN`)**: [`frontend/src/features/policies/usePolicies.ts`](../frontend/src/features/policies/usePolicies.ts#L119-L137) edits a rule by deactivating the old rule (`PATCH`) and `POST /api/v1/rules` with the **same `ruleCode`**. Because `PolicyRule.rule_code` has `unique=True` in [`backend/app/db/models.py`](../backend/app/db/models.py#L329), this fails with `409 Conflict` on the real backend.

---

## 3. Capability Gap Matrix (Sections 4–12)

Legend:
- **DONE**: Implemented and verified by an executed test or command in this audit.
- **PARTIAL**: Exists in part, lacks key contract/hardening requirements, or has untested external paths.
- **MISSING**: Not implemented.
- **BROKEN**: Implemented in a way that fails contract/expected behavior.
- Effort: **S** (< 0.5 day), **M** (0.5–2 days), **L** (> 2 days).

### Section 4 — API Contract

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec & `BACKEND_GAPS.md` | Effort |
| --- | --- | --- | --- | --- | --- |
| 4.1 | Global `/api/v1`, `X-Request-ID`, unified error envelope | **PARTIAL** | `backend/app/factory.py#L186-L199`, `backend/app/core/exceptions.py` | Only `DocketError` returns `{error: {code, message, details}}`; missing `request_id` in envelope & `X-Request-ID` response header; FastAPI `HTTPException`/`RequestValidationError` return `{detail: ...}` | S |
| 4.2 | Cursor pagination (`?cursor=&limit=`) across list endpoints | **PARTIAL** | `backend/app/api/v1/claims.py#L59-L78`, `reviews.py#L38-L52`, `audit.py#L23-L35` | Offset-only (`limit`/`offset`); no `cursor` query param or `next_cursor`/`nextCursor` in `ClaimListOut` / `ReviewQueueListOut` / audit list | S |
| 4.3 | Auth (`login`, `logout`, `refresh`, `me`), cookies + CSRF | **PARTIAL** | `backend/app/api/v1/auth.py`, `backend/app/api/deps.py#L74-L93` | `login`, `register`, `bootstrap-admin`, `users`, `/auth/me` work (Bearer JWT). Missing `POST /auth/logout`, `POST /auth/refresh`, `GET /me` alias, httpOnly/Secure/SameSite=Strict cookies, rotating refresh tokens, CSRF check | M |
| 4.4 | Server-side RBAC + object-level ownership | **PARTIAL** | `backend/app/api/deps.py#L95-L107`, `backend/app/services/claim_service.py#L186-L215` | Works on existing endpoints (`test_auth_rbac.py`, `test_claims_idempotency_and_documents.py`), but lacks systematic permission-matrix test across all routes x roles | S |
| 4.5 | `POST /claims` (idempotent + multipart/presigned) | **PARTIAL** | `backend/app/api/v1/claims.py#L32-L52`, `backend/app/services/claim_service.py#L67-L183` | JSON + `Idempotency-Key` verified; missing `department` field on `Claim`/`ClaimDetailOut`, `submitter_name`, `ai_summary`/`ai_confidence`/`recommended_action`/`verdict`, multipart combined creation, `POST /uploads/presign`, `idempotency_keys` table | M |
| 4.6 | `GET /claims/{id}/document` (presigned URL) & `GET /documents/{id}` | **PARTIAL** | `backend/app/api/v1/documents.py#L52-L70` | `GET /documents/{id}` streams bytes with RBAC (`test_claims_idempotency_and_documents.py`); missing `GET /claims/{id}/document` presigned GET URL (`~5 min` expiry) and `preview_url` | S |
| 4.7 | `GET /claims/{id}/fields` (value, confidence, `bbox`) | **MISSING** | `backend/app/db/models.py#L161-L180` | `ExtractedData` stores only aggregate `confidence_score` and `normalized_payload`; no per-field `extracted_fields` table with `confidence`, normalized `bbox` (0–1), `source`, `corrected_by`, and no `GET /claims/{id}/fields` | M |
| 4.8 | `PUT /claims/{id}/fields` & `POST /claims/{id}/resume` (`BACKEND_GAPS.md`) | **PARTIAL** | `backend/app/api/v1/reviews.py#L71-L88` | `POST /reviews/claims/{id}/manual-correction` exists (returns `ReviewDecisionOut`, requeues instead of resuming graph). Missing `POST /claims/{id}/resume` (`ManualCorrectionInSchema` -> `ClaimDetailSchema`), `PUT /claims/{id}/fields`, and LangGraph checkpoint resume | M |
| 4.9 | `GET /claims/{id}/stream` (`BACKEND_GAPS.md`) & `/events` SSE | **MISSING** | `frontend/src/api/sse.ts`, `docs/BACKEND_GAPS.md#L26-L140` | No SSE endpoint; `POST /claims/{id}/process` runs synchronously. Missing `sse-starlette` stream, `Last-Event-ID` replay, 15s heartbeat, cookie/header auth | M |
| 4.10 | `GET /claims/{id}/findings` (validation checks, diff, full citations) | **PARTIAL** | `backend/app/api/v1/claims.py#L91-L105`, `backend/app/schemas/audit.py#L14-L28` | Route exists, but lacks `source_field_key`, `effective_date`/`excerpt`/`cited_span`/`in_force_on_claim_date` on citations, and `DuplicateFieldDiff` fields on duplicate matches | M |
| 4.11 | `GET /claims/{id}/trace` (`BACKEND_GAPS.md`) | **MISSING** | `backend/app/workflow/graph.py#L581-L595`, `docs/BACKEND_GAPS.md#L1277-L1407` | Trace list is stuffed inside `AuditEvent(event_type="workflow.completed").payload`; no `agent_runs` table and no `GET /claims/{id}/trace` (`ClaimTraceSchema`), no secret redaction by role | M |
| 4.12 | `POST /reviews/claims/{id}/decision` (+ `/claims/{id}/decision` alias) | **PARTIAL** | `backend/app/api/v1/reviews.py#L55-L68`, `backend/app/services/review_service.py#L74-L139` | Supports 4 actions; missing `client_request_id` idempotency, missing required-reason enforcement (reject/escalate/clarify/flagged approve), missing strict state-machine transition table, missing `clarification_question` field persistence | M |
| 4.13 | `POST /reviews/batch-approve` (`BACKEND_GAPS.md`) & `/decisions/batch-approve` | **MISSING** | `docs/BACKEND_GAPS.md#L2004-L2161` | No atomic fast-lane batch-approve endpoint | S |
| 4.14 | Clarification round-trip (`GET/POST .../clarifications`, `POST .../clarification-reply`) | **MISSING** | `docs/BACKEND_GAPS.md#L607-L1042` | Only `request_clarification` status exists; no `clarifications` table, no `POST /claims/{id}/clarification-reply` (`ClarificationReplyInSchema` -> `ClaimDetailSchema`), no workflow re-entry | M |
| 4.15 | `GET /notifications` & `/inbox` aliases | **PARTIAL** | `backend/app/api/v1/notifications.py` | `GET /notifications` & `POST /notifications/{id}/read` verified; missing `claim_number`/`question` fields and `/inbox` aliases | S |
| 4.16 | Policy CRUD + ingestion status + `reingest` + soft delete | **PARTIAL** | `backend/app/api/v1/policies.py` | Upload, list, get, search, `ingest`, `deactivate` exist; missing `GET /policies/{id}/ingestion` (granular stages), `POST /policies/{id}/reingest` alias, `DELETE /policies/{id}` soft retire | S |
| 4.17 | Rules: `POST /rules/extract/{policy_id}`, versioned `PUT /rules/{id}`, `GET /rules/active` | **BROKEN** | `backend/app/db/models.py#L329`, `backend/app/services/rule_service.py#L61-L84`, `frontend/src/features/policies/usePolicies.ts#L119-L137` | `PATCH /rules/{id}` mutates in place; `PolicyRule.rule_code` has `unique=True` so frontend's versioned edit (`deactivate` + `POST /rules` with same `ruleCode`) fails with `409 Conflict`. Missing `PUT /rules/{id}` versioning, `POST /rules/extract/{policy_id}`, `GET /rules/active` | M |
| 4.18 | `GET / POST /claims/{id}/chat` (`BACKEND_GAPS.md`) | **MISSING** | `docs/BACKEND_GAPS.md#L1044-L1275` | No claim-scoped chat endpoint, no Postgres thread/message memory, no SSE streaming + JSON fallback, no strict refusal on missing policy evidence | M |
| 4.19 | `GET /insights` & `POST /insights/evaluations/run` (`BACKEND_GAPS.md`) + `/evaluations` | **MISSING** | `docs/BACKEND_GAPS.md#L1712-L1957` | No insights KPI aggregation, no evaluation runs/cases tables, no `/insights`, `/insights/summary`, `/evaluations`, `/evaluations/{id}`, `/insights/evaluations/run` | M |
| 4.20 | `GET /audit/events`, `GET /audit/export.csv`, `GET /audit/verify` | **PARTIAL** | `backend/app/api/v1/audit.py`, `docs/BACKEND_GAPS.md#L1959-L2002` | `GET /audit/events` exists (offset only, lacks `hash`/`prev_hash`/`claim_number`/`actor_name`); missing `/audit/verify` and `/audit/export.csv` | M |
| 4.21 | `GET /ops/jobs`, `POST /ops/jobs/{id}/retry`, `GET/PUT /ops/failure-simulation` (+ `/ops/runs`, `/ops/failed-jobs`, `/ops/chaos`) | **MISSING** | `docs/BACKEND_GAPS.md#L1409-L1710` | No job persistence table, no `/ops/*` routes, no admin chaos/failure-simulation controls | M |
| 4.22 | `GET /healthz`, `GET /readyz`, `GET /metrics` | **PARTIAL** | `backend/app/api/v1/health.py` | `/health` and `/ready` verified; missing `/healthz` & `/readyz` aliases, cached LLM-reachability check, and internal Prometheus `/metrics` endpoint | S |

### Section 5 — Workflow Design (LangGraph)

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 5.1 | Typed `ClaimState` + **Postgres checkpointer** (`thread_id = claim_id + run_id`) | **PARTIAL** | `backend/app/workflow/graph.py#L48-L64,L140` | Uses in-memory `MemorySaver` (lost on worker restart); missing `langgraph-checkpoint-postgres` (`PostgresSaver`), `run_id`, retry counters, error log | M |
| 5.2 | Quality gate `interrupt()` + resume from `normalize`/`confidence_check` | **PARTIAL** | `backend/app/workflow/graph.py#L364-L403` | Currently terminates graph (`-> route_manual_correction -> END`) and re-runs from `START` (`retrieve_documents` + `ocr_extract`) on requeue instead of `interrupt()` + checkpoint resume at `normalize` | M |
| 5.3 | Parallel fan-out + barrier + isolated `AgentFailure` degradation | **PARTIAL** | `backend/app/workflow/graph.py#L535-L541` | True LangGraph fan-out to 3 nodes + fan-in exists, verified in `test_langgraph_pipeline.py`; however, an unhandled agent exception crashes the whole graph instead of returning typed `AgentFailure` and degrading route to human review | M |
| 5.4 | Validation agent (deterministic `Decimal`, currency, category whitelist, `lookup_rules`) | **PARTIAL** | `backend/app/agents/validation_agent.py` | `Decimal` math, required fields, date checks, verified `PolicyRule` caps work (`test_langgraph_pipeline.py`). Missing static FX conversion table for multi-currency rules and configurable category whitelist | M |
| 5.5 | Duplicate detection agent (fingerprints, `rapidfuzz`, windows, doc-hash, diffs) | **PARTIAL** | `backend/app/agents/duplicate_agent.py` | Exact fingerprint & `difflib` fuzzy match work (`test_langgraph_pipeline.py`). Missing `rapidfuzz`, documented employee history window, cross-employee flagging, SHA-256 document-hash match, and field-level `DuplicateFieldDiff` output | M |
| 5.6 | Policy intelligence agent (date-filtered RAG, rerank, citation verification, rule precedence) | **PARTIAL** | `backend/app/agents/policy_rag_agent.py` | Date-filtered vector search (`effective_on <= invoice_date`) works (`test_policies_faiss_and_rules.py`), but lacks verbatim citation-span verification, MMR/threshold, and explicit LLM-vs-rule conflict detection | M |
| 5.7 | Synthesis agent (verdict, recommendation, confidence, consistency check) | **PARTIAL** | `backend/app/agents/synthesis_agent.py` | Consistency guard works (`test_ocr_and_llm_adapters.py`), but missing `ai_summary`, `ai_confidence`, `recommended_action`, `verdict` persistence on `Claim` | S |
| 5.8 | Deterministic table-driven router (`compliant`, `needs_information`, `non_compliant`, `escalated`) | **PARTIAL** | `backend/app/agents/synthesis_agent.py#L27-L56` | Routing logic lives inside `run_synthesis_agent` rather than an explicit table-driven router checking approval matrix thresholds, agent failures, low confidence, conflicts, and fraud signals | M |
| 5.9 | Human review node (`interrupt()`, clarify park/re-enter, 2-level escalation) | **MISSING** | `backend/app/services/review_service.py` | Decisions only update DB rows outside LangGraph; no graph `interrupt()`, no clarify re-entry, no second-level escalation matrix | M |
| 5.10 | Per-node `agent_runs` trace, SSE events, audit events, structured logs | **PARTIAL** | `backend/app/workflow/graph.py#L581-L596` | Only writes one `workflow.completed` audit event at end; missing per-node `agent_runs` rows and live workflow events | M |
| 5.11 | Three memory layers (Checkpointer, Chat memory, Bounded employee history) | **PARTIAL** | `backend/app/workflow/graph.py#L140`, `duplicate_agent.py#L64` | Checkpointer is ephemeral `MemorySaver`; chat memory does not exist; duplicate scan has no documented bounded employee history window | M |

### Section 6 — Agents, Tools & Prompts

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 6.1 | Named, typed tools with timeouts, redacted logging, and unit tests (`fetch_from_s3`, `ocr_extract`, `search_fingerprints`, `retrieve_policy`, `lookup_rules`, `compute_totals`, `verify_citation`) | **MISSING** | `backend/app/agents/*.py`, `backend/app/adapters/*.py` | Logic is inline inside agents/adapters; no formal typed tool wrappers, per-tool timeouts, redacted tool invocation logs, `verify_citation`, or `compute_totals` tools | M |
| 6.2 | Versioned prompt files (`prompts/<agent>/v*.md`) with untrusted-content delimiters | **MISSING** | `backend/app/adapters/llm.py#L310-L443` | Prompts are hardcoded strings inside `llm.py`, lack untrusted-data delimiters/instructions, and prompt version is not recorded in traces | S |
| 6.3 | Temperature 0, deterministic seeding, Redis LLM response caching (TTL) | **PARTIAL** | `backend/app/adapters/llm.py#L278,L383` | `temperature=0.0` is set in HTTP adapters (unverified live); no seeding, no Redis/queue LLM response caching by `(model, prompt_version, input_hash)` | S |
| 6.4 | Output schemas (`confidence`, `evidence_refs`, `limitations`) | **PARTIAL** | `backend/app/adapters/llm.py#L31-L77` | `PolicyAnalysisOutput` and `AuditSynthesisOutput` lack `confidence` (on analysis), `evidence_refs`, and `limitations` fields | S |

### Section 7 — OCR & RAG Pipeline

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 7.1 | OCR: rasterizing (`PyMuPDF`/`pdf2image`), OpenCV deskew/denoise, per-field text + confidence + normalized `bbox` (0–1) | **PARTIAL** | `backend/app/adapters/ocr.py` | Text & text-layer `pypdf` work (`test_ocr_and_llm_adapters.py`); `tesseract` binary absent locally, no PDF rasterizing for scanned PDFs, no OpenCV preprocessing, no per-field confidence or normalized `bbox` | L |
| 7.2 | Policy ingestion: async, idempotent, resumable per stage, scanned-PDF OCR fallback, tables intact | **PARTIAL** | `backend/app/ingestion/pipeline.py`, `extractor.py`, `chunker.py` | DOCX/text/pypdf extraction, section-aware chunking, and draft rule extraction work (`test_policy_ingestion.py`); lacks per-stage checkpointing/status (`extracting`/`chunking`/`embedding`/`indexing`), scanned-PDF OCR fallback, table-preservation guarantee for PDFs, and content hash deduplication | M |
| 7.3 | Embeddings: local free `sentence-transformers` / `fastembed` (CPU, singleton, pinned model name) | **PARTIAL** | `backend/app/adapters/embeddings.py` | Only `LocalHashEmbeddingProvider` (lexical hashing, no semantic model) exists; `embedding_model` name is not stored per chunk/vector | M |
| 7.4 | Retrieval: metadata-filtered search + optional BM25 hybrid + MMR + min-similarity threshold | **PARTIAL** | `backend/app/services/policy_service.py#L209-L263` | Pre-filtered FAISS cosine search (`category`, `version`, `effective_on`) verified; lacks BM25 hybrid (`rank_bm25`), MMR diversity, and min-similarity threshold returning "no relevant policy found" | M |
| 7.5 | Labeled retrieval eval set (`hit@k`, `MRR`) | **MISSING** | — | No retrieval benchmark dataset or `hit@k` / `MRR` computation | M |

### Section 8 — Reliability & Resilience

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 8.1 | Error taxonomy (`Transient`, `Permanent`, `Degraded`) + backoff with full jitter + `Retry-After` | **PARTIAL** | `backend/app/core/exceptions.py`, `backend/app/worker/runner.py#L105-L129` | `TransientProcessingError` triggers immediate re-enqueue up to `max_job_retries`; no `Permanent`/`Degraded` taxonomy, no exponential backoff/jitter (`tenacity`), no `Retry-After` handling | M |
| 8.2 | LLM resilience (Pydantic repair retry -> fallback model -> deterministic safe fallback, circuit breaker, rate/concurrency limiter) | **PARTIAL** | `backend/app/adapters/llm.py#L251-L452` | Single-shot HTTP adapters raise `TransientProcessingError` on validation error (untested live); no repair re-prompt, no primary->secondary->safe-fail chain, no circuit breaker, no token-bucket rate limiter / concurrency semaphore | M |
| 8.3 | Idempotent requests & jobs (claim create, decisions, worker double-run) | **PARTIAL** | `backend/app/services/claim_service.py#L82-L93` | Claim creation `Idempotency-Key` verified; decisions lack `client_request_id` idempotency; `agent_findings` lacks uniqueness/idempotent upsert across retries; no `idempotency_keys` table | M |
| 8.4 | Job persistence, DLQ, and `/ops/jobs/{id}/retry` from checkpoint | **PARTIAL** | `backend/app/worker/runner.py#L123-L138` | `ClaimWorker` pushes raw JSON to Redis/memory DLQ (`test_worker_retries_dlq.py`), but jobs are not persisted in SQL so DLQ jobs cannot be listed or retried via API | M |
| 8.5 | Crash recovery (stuck `processing` claims on startup) & graceful `SIGTERM` | **MISSING** | `backend/app/worker/runner.py#L202-L221` | Only catches `KeyboardInterrupt`; no `SIGTERM` handler and no startup scan for stuck `processing` claims | M |
| 8.6 | Chaos / failure simulation middleware (`injected=true` trace tag, ephemeral, prod-guarded) | **MISSING** | — | Not implemented (`failure_simulation` in `BACKEND_GAPS.md`) | M |
| 8.7 | Timeouts everywhere + queue backpressure (429/503) + max pages / max size | **PARTIAL** | `backend/app/core/config.py#L49,L71` | Only `max_upload_size_bytes` and `llm_timeout_seconds` exist; missing DB statement timeout, OCR per-page timeout, workflow deadline, max PDF pages, queue depth backpressure | M |

### Section 9 — Data Model & Migrations

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 9.1 | Alembic reversible migrations + `seed` script (`NUMERIC(14,2)`, `timestamptz`) | **MISSING** | `backend/app/db/session.py#L46-L50`, `models.py` | Uses `Base.metadata.create_all`; money columns are `Numeric(12,2)` (not `14,2`); no `alembic/`, no migration CI test, no demo seed script | M |
| 9.2 | Missing tables (`extracted_fields`, `agent_runs`, `duplicate_matches`, `policy_versions`, `clarifications`, `chat_threads`/`chat_messages`, `jobs`/`failed_jobs`, `evaluation_runs`/`evaluation_cases`, `idempotency_keys`, `fx_rates`) | **MISSING** | `backend/app/db/models.py` | 12 tables exist; 10+ required tables and several columns (`department`, `ai_summary`, `ai_confidence`, `recommended_action`, `verdict`, `clarification_question`, `hash`/`prev_hash`) are missing | L |
| 9.3 | Append-only tamper-evident audit hash chain + DB `REVOKE`/trigger + `/audit/verify` | **MISSING** | `backend/app/db/models.py#L242-L261`, `services/audit_service.py` | `AuditEvent` has no `hash`/`prev_hash`, no serialized hash computation, no DB trigger blocking `UPDATE`/`DELETE`, no `/audit/verify` | M |
| 9.4 | Indexes, check constraints (state machine), soft deletes for policies | **PARTIAL** | `backend/app/db/models.py` | Basic column indexes + FKs exist; missing state-machine CHECK constraints, composite query indexes (`risk`, `status`, `created_at`, `vendor`), and `deleted_at` soft delete | S |

### Section 10 — Observability

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 10.1 | `structlog` JSON logging + `request_id`/`claim_id`/`run_id` + secret/OCR redaction + CloudWatch | **PARTIAL** | `backend/app/core/logging.py` | Basic stdlib `JsonFormatter` exists; `request_id` is never populated via contextvars/middleware, no `structlog`, no redaction filter, no CloudWatch shipping config | M |
| 10.2 | Prometheus `/metrics` (latency, agent durations, retries, tokens, cost, queue, DLQ, cache, fallback, agreement) | **MISSING** | — | No `prometheus-client` dependency or `/metrics` endpoint | M |
| 10.3 | OpenTelemetry spans + optional Langfuse + `agent_runs` trace rows | **PARTIAL** | `pyproject.toml`, `backend/app/workflow/graph.py` | `opentelemetry-api` is installed transitively only; no FastAPI/SQLAlchemy/Redis instrumentation, no Langfuse hook, no `agent_runs` persistence | M |
| 10.4 | Dashboards, 3–4 alarms, AWS Budget alert config | **MISSING** | — | No CloudWatch/Grafana dashboard JSON or alarm templates | S |
| 10.5 | Cost tracking table/model pricing + daily cost/token cap safe degradation | **MISSING** | — | `token_usage` counts exist only in `workflow.completed` payload; no INR/USD pricing config, no per-step cost calculation, no daily budget cap | S |

### Section 11 — Security

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 11.1 | `argon2id`, short-lived access + rotating refresh, login lockout/rate limiting, permission matrix tests | **PARTIAL** | `backend/app/core/security.py`, `backend/app/api/deps.py` | Uses PBKDF2-HMAC-SHA256 (`200k` iters) & 60-min JWT; missing `argon2-cffi`, refresh rotation, `slowapi` rate limiting / lockout, full role x route permission matrix test | M |
| 11.2 | Upload hardening: magic bytes (`python-magic`), max pages, strip metadata, SSE-S3, presigned URLs | **PARTIAL** | `backend/app/adapters/storage.py#L16-L46` | Checks extension + size + path traversal + SHA-256 (`test_claims_idempotency_and_documents.py`); missing magic-byte inspection, PDF page-count cap, EXIF/metadata stripping, `ServerSideEncryption="AES256"` in `S3ObjectStorage`, presigned URLs | M |
| 11.3 | Prompt-injection defence + red-team test invoices | **MISSING** | `backend/app/adapters/llm.py` | Raw claim/OCR/policy JSON passed directly without untrusted delimiters or injection instructions; no red-team test fixtures | M |
| 11.4 | Secrets management (SSM Parameter Store, `detect-secrets`), security headers, restricted `/metrics`/`/docs`, IAM docs | **PARTIAL** | `.gitignore`, `.env.example` | `.env` is properly gitignored; missing `detect-secrets` pre-commit, HSTS/CSP/security headers middleware, `/docs` prod restriction, `/metrics` internal restriction, IAM/SSM setup | M |
| 11.5 | PII redaction before external LLM calls | **MISSING** | `backend/app/agents/policy_rag_agent.py` | Sends raw `vendor_name`, `submitter_id`, `description` directly to LLM adapter | S |

### Section 12 — Evaluation Harness & Quality Tooling

| ID | Capability | Status | Evidence / File Paths | Gaps vs Spec | Effort |
| --- | --- | --- | --- | --- | --- |
| 12.1 | `docs/TARGETS.md` numeric SLOs & targets | **MISSING** | — | No `docs/TARGETS.md` file | S |
| 12.2 | Synthetic dataset generator (`eval/`, >= 200 claims, realistic noisy PDFs/JPGs, policy versions, red-team) | **MISSING** | — | No `eval/` directory or synthetic PDF/image generator | L |
| 12.3 | Metrics + 3 baselines (`no-RAG LLM`, `single-agent`, `rules-only`) + CLI + `--ci-small` gate + DB persistence | **MISSING** | — | No eval runner, no baselines, no `evaluation_runs` persistence | L |
| 12.4 | Tooling: `ruff`, `mypy`, `pytest-cov` (>= 80%), `hypothesis`, `testcontainers`, `schemathesis`, contract test vs zod schemas, `bandit`, `pip-audit`, `locust`, GitHub Actions CI/CD | **PARTIAL** | `pyproject.toml`, `.github/workflows/frontend.yml` | Only `pytest` (28 tests) and `frontend.yml` exist; no backend CI workflow, no `ruff`/`mypy` config, no coverage gate, no `schemathesis`/contract test, no `testcontainers`, no `bandit`/`pip-audit`, no `locust` | L |

---

## 4. Summary Count

| Section | DONE | PARTIAL | MISSING | BROKEN |
| --- | --- | --- | --- | --- |
| 4. API Contract (22) | 0 | 13 | 8 | 1 |
| 5. Workflow Design (11) | 0 | 10 | 1 | 0 |
| 6. Agents & Tools (4) | 0 | 2 | 2 | 0 |
| 7. OCR & RAG (5) | 0 | 4 | 1 | 0 |
| 8. Reliability (7) | 0 | 5 | 2 | 0 |
| 9. Data Model (4) | 0 | 1 | 3 | 0 |
| 10. Observability (5) | 0 | 2 | 3 | 0 |
| 11. Security (5) | 0 | 3 | 2 | 0 |
| 12. Eval & Quality (4) | 0 | 1 | 3 | 0 |
| **Total (67)** | **0** | **41** | **25** | **1** |

> **Why DONE = 0 at B0 baseline granularity**: Each capability row above bundles full Sections 4–12 hardening requirements (e.g., Postgres checkpointer, cookies/CSRF, Prometheus, magic bytes, Alembic). Core prototype behaviors existed in part during the initial B0 audit and were systematically hardened across Milestones B0–B7 below.

---

## 5. Final Implementation Status (Post-Milestone B7, 2026-12-11)

All planned hardening milestones **B0–B7** are implemented on `master`:
- **Frontend-Backend Contract Parity**: [docs/FEATURES.md](FEATURES.md) auto-generates **23 / 23 `REAL`** feature adapters (zero `MOCK` gaps remaining), with Pydantic response shapes verified against Zod-derived schemas and generated OpenAPI types (`frontend/src/api/openapi.json`).
- **B0 (`PolicyRule` fix + tooling + structured logging/health)**: Fixed `PolicyRule.rule_code` versioning uniqueness bug, added `/healthz`, `/readyz`, request IDs, `structlog` redaction, ruff/mypy/pytest CI skeleton.
- **B1 (Data model + Auth + Audit Chain + Idempotency)**: Added Alembic migrations, `NUMERIC(14,2)` & UTC timestamps, `argon2id`, rotating httpOnly `SameSite=Strict` refresh cookies with CSRF, RBAC permission matrix tests, append-only SHA-256 `audit_events` hash chain with immutability triggers + `/api/v1/audit/verify` & `/audit/export.csv`.
- **B2 (LangGraph Hardening + SSE + Trace)**: Added `PostgresSaver` / `MemorySaver` builder, quality-gate `interrupt()`/`resume` skipping OCR, parallel fan-out + barrier with isolated `AgentFailure` fallback, deterministic table-driven router (`evaluate_routing_table`), `AgentRun` trace persistence (`/trace` role-redacted), and `Last-Event-ID` SSE stream replay.
- **B3 (Agents, Named Tools, RAG & LLM Resilience)**: Added 7 typed/timeout-guarded tools (`fetch_from_s3`, `ocr_extract`, `search_fingerprints`, `retrieve_policy`, `lookup_rules`, `compute_totals`, `verify_citation`), static `fx_rates`, `rapidfuzz` fuzzy & cross-employee duplicate matching, date-filtered FAISS (`4x k` over-fetch + Postgres rebuild), versioned prompts with untrusted-content delimiters + PII tokenization, JSON-repair -> fallback -> safe-fail resilience, Redis LLM caching, daily cost cap, and `fastembed` support.
- **B4 (Human-in-the-Loop)**: Added strict claim state machine transitions, `client_request_id` idempotent decisions, required reasons on flags/rejects/escalations, atomic `/reviews/batch-approve`, clarification round-trip re-entry, `/inbox` notifications, and `PUT /claims/{id}/fields` + `/resume`.
- **B5 (Policy Admin & Ask-Why Chat)**: Added staged policy ingestion progress (`/policies/{id}/ingestion`, `/reingest`, soft `DELETE`), versioned immutable rule updates (`PUT /rules/{id}`, `/rules/extract/{policy_id}`, `/rules/active`), and Postgres-backed windowed + summarized `/claims/{id}/chat` with verified policy citations and refusal guard.
- **B6 (Eval Harness, Ops & Chaos)**: Added 204-claim synthetic dataset generator (`eval/`), 3 baselines, `--ci-small` regression gate, persisted `evaluation_runs`, `/insights`, `JobRecord`/`FailedJob` DLQ retry (`/ops/jobs/{id}/retry`), and ephemeral admin chaos (`/ops/failure-simulation` tagged `injected=true`).
- **B7 (Deploy, Backups, Load, Security & Docs)**: Added `nginx-ssl.conf` + `generate-self-signed.sh`, `tesseract-ocr`/`poppler-utils` in worker/backend image, CloudWatch dashboard + 4 alarms + AWS Budget config, `.github/workflows/deploy.yml` + `scripts/deploy_ec2.sh` + `scripts/smoke_test.sh`, `scripts/backup_restore.py` verified restore drill, `scripts/rotate_secrets.py` & `scripts/reset_demo.py`, `scripts/run_load_benchmark.py` (50 concurrent submissions) + `load/locustfile.py`, [docs/ARCHITECTURE.md](ARCHITECTURE.md), and [docs/RUNBOOK.md](RUNBOOK.md).

**Remaining Live Host Checks (tracked in [docs/DEPLOY.md](DEPLOY.md))**: PostgreSQL-specific CI/EC2 checks (`PostgresSaver`, Postgres `REVOKE`/trigger check, `pg_dump`/`psql` restore drill), Linux container `tesseract-ocr` + `poppler-utils` OCR scan check, live Gemini/OpenAI quota check, live S3 IAM Role upload/presign, and 50-user EC2 Locust run.
