# Docket System Architecture

> **Stack**: FastAPI · LangGraph · SQLAlchemy 2 + Alembic · PostgreSQL (Supabase) / SQLite · FAISS · React 19 + TypeScript + TanStack Router/Query + Zod

Docket is an automated expense-claim audit and policy-compliance platform designed around a strict separation between **deterministic financial/policy correctness** and **bounded, citation-verified LLM judgment**.

---

## 1. Architectural Principles & High-Level Topology

### Core Design Principles
1. **Deterministic Correctness First**: Monetary arithmetic (`Decimal` / `NUMERIC(14,2)`), static FX conversion (`fx_rates`), Indian GST/GSTIN checksum and CGST/SGST/IGST validation, exact/fuzzy/hash/dHash duplicate screening, `PolicyRule` cap enforcement, table-driven routing (`ROUTING_TABLE`), lifecycle state transitions, and SHA-256 audit chaining are all implemented in pure, deterministic Python.
2. **Bounded, Verifiable LLM Judgment**: LLMs handle unstructured policy interpretation (`policy_rag`), multi-agent synthesis summaries (`synthesis`), conversational explanations (`chat`), and multimodal receipt OCR (`ocr_vision`). Every LLM output is strictly validated via Pydantic v2, cannot execute write actions or override deterministic routes, and has its citations verified verbatim against retrieved chunks.
3. **Ports & Adapters Across Both Tiers**:
   - **Backend adapters**: `LLMProvider`, `EmbeddingProvider`, `FaissPolicyVectorStore`, `OcrAdapter`, `ObjectStorageBackend`, and `QueueBackend` sit behind protocol/interface boundaries so the full workflow and test suite can run offline without external keys or services.
   - **Frontend ports**: UI features consume typed port interfaces (`frontend/src/api/ports/`) backed interchangeably by live FastAPI adapters (`frontend/src/api/real/`) or deterministic MSW mock adapters (`frontend/src/api/mock/`).

### Runtime Topology

```mermaid
flowchart LR
    U["React 19 + TypeScript SPA<br/>(TanStack Router/Query + Zod)"] -->|"REST + SSE (/api/v1/*)<br/>Bearer JWT + Refresh/CSRF Cookies"| API["FastAPI App (uvicorn)<br/>backend/app/factory.py"]

    subgraph Persistence["Relational & Vector State"]
        PG[("PostgreSQL (Supabase) / SQLite<br/>27 ORM Tables + LangGraph Checkpoints")]
        FAISS[("FAISS IndexIDMap2(IndexFlatIP)<br/>./data/faiss/policies.index")]
        OBJ[("Object Storage<br/>Local Disk (./data/s3) or AWS S3")]
    end

    subgraph Async["Queue, Cache & Worker"]
        Q[("QueueBackend<br/>In-Memory or Redis 7")]
        W["ClaimWorker<br/>(In-process drain or standalone runner)"]
    end

    subgraph Providers["AI & OCR Adapters"]
        OCR["HybridOcrAdapter<br/>pypdf / PyMuPDF / Tesseract / Vision LLM"]
        LLM["ResilientLLMProvider<br/>Primary -> Fallback -> Tertiary -> Safe Fallback"]
    end

    API -->|"SQLAlchemy 2 / psycopg3"| PG
    API -->|"Upload / Stream Bytes"| OBJ
    API -->|"Search / Rebuild"| FAISS
    API -->|"Enqueue / Cache / Chaos / Rate Limit"| Q
    W -->|"Pop Claims & Policies / Recover Stuck"| Q
    W -->|"LangGraph StateGraph + PostgresSaver"| PG
    W -->|"Fetch Originals"| OBJ
    W -->|"Retrieve Policy Chunks"| FAISS
    W --> OCR
    OCR -.->|"Scanned / Low-conf Fallback"| LLM
    W -->|"Bounded + Cached Calls"| LLM
```

---

## 2. Backend Composition, Data Model & API Surface

### 2.1 Application Container & Settings
- **Configuration** ([backend/app/core/config.py](../backend/app/core/config.py)): Pydantic v2 `Settings` loaded from `.env` with startup validators enforcing:
  - Production guards (`app_env == "production"` rejects default/short `SECRET_KEY < 32` chars, `DEBUG=true`, wildcard `CORS_ORIGINS`, SQLite URLs, and `COOKIE_SECURE=false`).
  - External LLM key validation when `llm_provider`, `llm_fallback_provider`, or `llm_tertiary_provider` is `openai`, `gemini`, or `groq`.
  - Automatic OpenAI-compatible base URL resolution via `resolve_openai_compatible_base_url` (e.g., `https://api.groq.com/openai/v1` for `groq`, `https://api.openai.com/v1` for `openai`).
- **Composition Root** ([backend/app/factory.py](../backend/app/factory.py)): `build_runtime_container` wires the SQLAlchemy engine, `ObjectStorageBackend`, `QueueBackend`, `EmbeddingProvider`, `FaissPolicyVectorStore`, `ResilientLLMProvider`, `HybridOcrAdapter`, `ClaimWorkflowOrchestrator`, `PolicyIngestionPipeline`, and `ClaimWorker` into an `AppContainer` shared by FastAPI (`create_app`) and the standalone worker (`build_worker_components`).

### 2.2 Relational Schema (27 Tables & Alembic Migrations)
Defined in [backend/app/db/models.py](../backend/app/db/models.py) and evolved via Alembic (`alembic/versions/0001_initial_schema.py` through `0003_dhash_gst_watermark_audit_fields.py`):

| Domain | Tables | Key Design Details |
| --- | --- | --- |
| **Auth & Security** | `users`, `refresh_tokens`, `idempotency_keys` | Argon2id password hashes; rotating refresh token family tracking (`family_id`, `revoked_at`, `replaced_by_id`); scoped API idempotency records |
| **Claims & Extraction** | `claims`, `claim_line_items`, `claim_documents`, `extracted_data`, `extracted_fields` | `NUMERIC(14,2)` monetary precision; `vendor_gstin`/`buyer_gstin`, `matched_rule_id`, `ai_summary`, `ai_confidence`, `verdict`; `claim_documents` stores `sha256_checksum`, 64-char `image_dhash`, `document_status`, and `document_status_evidence`; `extracted_fields` stores per-field `confidence`, normalized `bbox_json`, and manual corrections |
| **Audit & Findings** | `agent_findings`, `duplicate_matches`, `agent_runs`, `workflow_events`, `audit_events` | Structured findings with JSON citations; field-level `DuplicateMatch` diffs; per-step `AgentRun` telemetry (`tokens_in`, `tokens_out`, `cost_inr`, `used_fallback`, `cache_hit`, `retries`, `injected`); ordered `WorkflowEvent` log for SSE replay; hash-chained `AuditEvent` ledger |
| **Human-in-the-Loop & Chat** | `review_decisions`, `clarifications`, `chat_threads`, `chat_messages`, `notifications` | `client_request_id` idempotent decisions; clarification prompt/reply tracking; per-`(claim_id, user_id)` chat threads with running summary; employee status notifications |
| **Policy Knowledge Base** | `policies`, `policy_versions`, `policy_chunks`, `policy_rules`, `fx_rates` | Unique `(title, version)`, soft-delete `deleted_at`; `policy_chunks.faiss_index_id` (`BigInteger` unique); versioned `policy_rules` (`is_verified` gate before enforcement); versioned `fx_rates` (`base_currency`, `quote_currency`, `rate`, `version`) |
| **Ops & Evaluation** | `jobs`, `failed_jobs`, `evaluation_runs`, `evaluation_cases` | Persistent `JobRecord` telemetry + `FailedJob` DLQ records; persisted benchmark `EvaluationRun` summaries and per-case outcomes |

- **Immutability Enforcement**: Migration `0001` installs database triggers on both PostgreSQL (`trg_audit_events_immutable` + `REVOKE UPDATE, DELETE ON audit_events FROM PUBLIC`) and SQLite (`trg_audit_events_prevent_update` / `trg_audit_events_prevent_delete`) so `audit_events` is strictly append-only at the storage engine level.

### 2.3 REST & SSE API Layer (`/api/v1`)
Assembled in [backend/app/api/v1/router.py](../backend/app/api/v1/router.py) across 12 routers:
- `health`: `/health`, `/healthz`, `/ready`, `/readyz` (cached LLM probe + DB/storage/queue/FAISS checks), `/metrics` (hidden from OpenAPI schema).
- `auth`: `/auth/register` (env-gated public registration), `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/me`, `/auth/bootstrap-status`, `/auth/bootstrap-admin`, `/auth/users`.
- `claims` & `documents`: claim creation (`Idempotency-Key`), cursor + offset list pagination (`next_cursor`), detail/findings/trace, SSE `/claims/{id}/stream`, synchronous `/process`, checkpoint `/resume`, `/clarification-reply`, `/chat` (`GET`/`POST`), document upload & RBAC-checked byte streaming (`/documents/{id}`).
- `reviews`: `/reviews/queue` (cursor + offset pagination), `/reviews/claims/{id}/decision`, `/reviews/batch-approve`, `/reviews/claims/{id}/manual-correction`, `/reviews/claims/{id}/decisions`.
- `policies` & `rules`: policy upload, list/get, manual chunk indexing, hybrid search (`/policies/search`), `/ingest`, `/deactivate`, and rule CRUD + `/rules/{id}/verify`.
- `notifications`, `audit`, `insights`, `ops`, `worker`: user notifications (`/notifications/*`), audit event query + `/audit/verify` + `/audit/export.csv`, `/insights` + `/insights/evaluations/run`, `/ops/jobs` + retry + `/ops/failure-simulation` + `/ops/agent-metrics`, and `/worker/drain` + `/worker/drain-policies`.
- **Unified Error Envelope & Request Correlation**: Middleware in [backend/app/factory.py](../backend/app/factory.py) attaches `X-Request-ID` to every response and formats all `DocketError`, `HTTPException`, and `RequestValidationError` responses as `{"error": {"code", "message", "request_id", "details?"}}`. In `production`, `/docs`, `/redoc`, and `/openapi.json` are disabled.

---

## 3. LangGraph Multi-Agent Workflow (`ClaimWorkflowOrchestrator`)

Implemented in [backend/app/workflow/graph.py](../backend/app/workflow/graph.py) using `StateGraph(ClaimWorkflowState)` and compiled with a persistent `PostgresSaver` (PostgreSQL) or `MemorySaver` (SQLite/tests) from [backend/app/workflow/checkpointer.py](../backend/app/workflow/checkpointer.py).

```mermaid
flowchart TD
    S["START"] --> FETCH["retrieve_documents<br/>Load claim + fetch bytes into transient doc_cache"]
    FETCH --> PRE["precheck_duplicate<br/>SHA-256 checksum & perceptual image dHash"]
    PRE -->|"all_docs_known = true<br/>(skip_known_bills)"| SHORT["precheck_short_circuit<br/>Escalate R1_PRECHECK_KNOWN_DOCUMENT"]
    SHORT --> END_NODE["END"]
    PRE -->|"Continue"| OCR["ocr_extract<br/>HybridOcrAdapter + watermark detection"]
    OCR --> NORM["normalize_and_check_confidence<br/>Enrich fields, line items, GST, fingerprint, ExtractedFields"]
    NORM --> QG{"Quality Gate<br/>(required fields + min_ocr_confidence<br/>or prior manual_correction)"}
    QG -->|"Failed"| ROUTE_MC["route_manual_correction<br/>Status: needs_manual_correction + notify"]
    ROUTE_MC --> WAIT["wait_for_correction<br/>LangGraph interrupt()"]
    WAIT -->|"POST /claims/{id}/resume"| NORM
    QG -->|"Passed"| FANOUT["start_parallel_analysis<br/>(LangGraph Parallel Super-Step)"]
    FANOUT --> VAL["validation_agent<br/>Decimal math, GSTIN, dates, lookup_rules"]
    FANOUT --> DUP["duplicate_agent<br/>search_fingerprints, rapidfuzz, dHash"]
    FANOUT --> RAG["policy_rag_agent<br/>retrieve_policy + LLM + verify_citation"]
    VAL --> BARRIER["parallel_barrier<br/>Collect AgentOutcome / AgentFailure"]
    DUP --> BARRIER
    RAG --> BARRIER
    BARRIER --> SYN["audit_synthesis<br/>LLM summary + evaluate_routing_table"]
    SYN --> END_NODE
```

### Key Workflow Behaviors
1. **Transient Binary Cache**: `retrieve_documents` loads uploaded bytes into an in-memory `configurable.doc_cache` keyed by run so raw binary files are never serialized into LangGraph checkpoint blobs.
2. **Pre-OCR Duplicate Short-Circuit**: When `skip_known_bills` is enabled (`true` by default), `precheck_duplicate` checks uploaded documents against historical non-rejected claims by SHA-256 `sha256_checksum` and perceptual `image_dhash` (Hamming distance `<= duplicate_image_max_distance`, default `12`). If all uploaded documents match prior claims, `precheck_short_circuit` persists `DOCUMENT_HASH_DUPLICATE` / `DuplicateMatch` rows, escalates the claim (`R1_PRECHECK_KNOWN_DOCUMENT`), and skips OCR and LLM calls entirely.
3. **Quality Gate & Checkpoint Resume**: If required fields (`vendor_name`, `invoice_date`, `total_amount > 0`, `category`, `currency`) are missing or OCR confidence is below `min_ocr_confidence` (`0.5`), `route_manual_correction` transitions the claim to `needs_manual_correction`, emits an SSE `quality_gate` event, and `wait_for_correction` pauses execution via `interrupt(...)`. Calling `POST /api/v1/claims/{claim_id}/resume` (or manual correction with requeue) resumes the same `thread_id` directly at `wait_for_correction -> normalize_and_check_confidence` without re-running `retrieve_documents` or `ocr_extract`.
4. **Parallel Fan-Out & Fault Isolation**: `validation_agent`, `duplicate_agent`, and `policy_rag_agent` execute concurrently in a LangGraph super-step, each opening its own short-lived SQLAlchemy `Session` from `session_factory`. Exceptions are caught per branch as typed `AgentFailure` objects (`parallel_barrier`) so one degraded branch never discards findings from healthy branches.
5. **Deterministic Table-Driven Routing** ([backend/app/workflow/router.py](../backend/app/workflow/router.py)): `evaluate_routing_table` evaluates `ROUTING_TABLE` strictly in priority order so LLM output can never downgrade risk or auto-approve flagged claims:

| Priority | Rule ID | Condition | Routed Status | Risk | Recommended Action |
| --- | --- | --- | --- | --- | --- |
| 1 | `R1_CRITICAL_OR_EXACT_DUPLICATE` | Any `critical` finding or `EXACT_DUPLICATE_CLAIM` | `escalated` | `critical` | `escalate` |
| 2 | `R2_RULE_CONFLICT` | `has_rule_conflict` (LLM vs verified `PolicyRule` disagreement) | `escalated` | `high` | `escalate` |
| 3 | `R3_AGENT_FAILURE_DEGRADED` | Non-empty `agent_failures` (`degraded=True`) | `escalated` | `high` | `escalate` |
| 4 | `R4_HIGH_AMOUNT_APPROVAL_MATRIX` | FX-normalized USD total `>= escalation_amount_threshold` (`5000.00`) or `admin` approval required on violation | `escalated` | `high` | `escalate` |
| 5 | `R5_POLICY_OR_MATH_VIOLATION` | Any `violation` finding | `non_compliant` | `medium` / `high` | `reject` |
| 6 | `R6_LOW_CONFIDENCE_OR_WARNING` | Confidence `< min_ocr_confidence`, `warning` finding, or `MISSING_RECEIPT` | `needs_information` | `medium` | `request_clarification` |
| 7 | `R7_ALL_CHECKS_PASSED` | Catch-all when all checks pass | `compliant` | `low` | `approve` |

6. **Post-Workflow Human Review & Clarification Lifecycle**: Terminal or review decisions (`approve`, `reject`, `request_clarification`, `escalate`) are enforced via `ReviewService` (`POST /api/v1/reviews/claims/{claim_id}/decision` and `/reviews/batch-approve`). When a reviewer requests clarification (`clarification_requested`), an employee's reply via `POST /api/v1/claims/{claim_id}/clarification-reply` persists the clarification + supporting documents and enqueues/runs a fresh audit pass.

---

## 4. Agents, Named Tools & Domain Subsystems

### 4.1 Named, Typed Agent Tools ([backend/app/agents/tools.py](../backend/app/agents/tools.py))
All tool invocations run through `_run_tool_logged`, which validates Pydantic input/output models, records duration, redacts sensitive arguments (`redact_value`), and enforces thread timeouts where configured:

| Tool | Purpose | Key Contract & Safety Behavior |
| --- | --- | --- |
| `fetch_from_s3` | Load uploaded document bytes | Thread-pooled `15s` timeout (`use_thread_timeout=True`), storage key containment check |
| `ocr_extract` | Run `HybridOcrAdapter` on document bytes | Returns normalized fields, line items, GST breakup, watermark status, confidence, and optional `bbox` |
| `compute_totals` | Recompute subtotal/tax/total & FX conversion | Pure `Decimal` math; static `fx_rates` DB lookup with `STATIC_FX_VERSION` fallback ([fx.py](../backend/app/agents/fx.py)) |
| `lookup_rules` | Fetch active verified `PolicyRule` rows | Filtered by `category`, `currency`, and `effective_date <= claim_date`; deterministic caps override LLM figures |
| `search_fingerprints` | Historical claim & document duplicate scan | Bounded by `duplicate_history_days` (`365d`); checks SHA-256 doc hash, exact fingerprint, `dHash` distance, and `rapidfuzz` fuzzy similarity with `DuplicateFieldDiff` details |
| `retrieve_policy` | Filtered hybrid FAISS + lexical policy search | Invokes `PolicyService.search_policies`, filters out hits `< rag_min_similarity_score` (`0.015`), auto-rebuilds missing index |
| `verify_citation` | Grounding check on emitted LLM citations | Normalizes whitespace and verifies `cited_span` / `excerpt` appears verbatim in the persisted `PolicyChunk` and checks `effective_date <= claim_date` |

### 4.2 3-Tier OCR Pipeline & Watermark Screening ([backend/app/adapters/ocr.py](../backend/app/adapters/ocr.py))
`HybridOcrAdapter` supports `OCR_BACKEND` modes (`auto`, `hybrid`, `tesseract`, `text_only`) and caps PDF rendering at `ocr_max_pdf_pages` (`5` by default):
1. **Plain Text & Text-Layer PDF**: `.txt`/`.md` decode directly (`plain_text`); `.pdf` extracts selectable text via `pypdf.PdfReader`.
2. **Rasterization + Tesseract**: Empty/scanned PDFs (and images `.png`/`.jpg`/`.jpeg`/`.webp`) render pages via `PyMuPDF` (`pymupdf`) and invoke `tesseract` CLI (`--psm 6`, `20s` timeout) when installed.
3. **Vision LLM Fallback (`ocr_vision/v1`)**: When `mode != "text_only"`, if Tesseract is unavailable, confidence `< min_ocr_confidence`, or `mode == "hybrid"` with sparse extracted fields, PNG page frames are sent to `ResilientLLMProvider.extract_receipt_vision` (implemented natively for OpenAI-compatible vision endpoints and Gemini `inline_data`).
4. **Watermark / Non-Final Document Detection**: `detect_watermark_status` flags `void`, `cancelled`, `proforma`, `duplicate_copy`, and `sample` markings on extracted text or vision output.

### 4.3 GSTIN & Perceptual Image Hashing Utilities
- **Indian GST Validation** ([backend/app/utils/gst.py](../backend/app/utils/gst.py)): Validates 15-character GSTIN regex (`GSTIN_PATTERN`), 2-digit Indian state/UT codes (`STATE_CODES`), and the mod-36 GST portal check character (`gstin_checksum_ok`), and normalizes `CGST`/`SGST`/`IGST`/`CESS` tax breakups based on intra-state vs inter-state seller/buyer state codes. `validation_agent` checks `gstin_required_above_inr` (`2500.00`) and flags invalid GSTINs or tax math mismatches beyond `validation_amount_tolerance_inr` (`1.00`).
- **Perceptual Image dHash** ([backend/app/utils/image_hash.py](../backend/app/utils/image_hash.py)): `compute_image_dhash` renders images (EXIF-transposed) or page 1 of PDFs (`150 DPI` via `PyMuPDF`) into `17x16` grayscale and computes a 256-bit (64-hex-char) difference hash (`dHash`). Hamming distance (`dhash_hamming_distance`) catches visually identical or subtly altered/re-saved receipts even when file bytes and SHA-256 checksums differ.

---

## 5. Policy Ingestion, Embeddings & Hybrid FAISS Retrieval

Managed by [backend/app/ingestion/pipeline.py](../backend/app/ingestion/pipeline.py) and [backend/app/services/policy_service.py](../backend/app/services/policy_service.py):

1. **Page-Preserving Extraction** ([extractor.py](../backend/app/ingestion/extractor.py)): Extracts `.pdf` (`pypdf` 1-indexed pages), `.docx` (`python-docx` preserving headings, paragraphs, Markdown-formatted tables, and page breaks), `.md`, and `.txt` (`\f` page breaks).
2. **Section-Aware Chunking** ([chunker.py](../backend/app/ingestion/chunker.py)): Tracks Markdown `#`, numbered (`3.1`), and uppercase headings while splitting long sections (`max_chars=900`, `overlap_chars=120`) with section and page metadata intact.
3. **Draft Rule Extraction** ([rule_extractor.py](../backend/app/ingestion/rule_extractor.py)): Extracts candidate `PolicyRule` rows (category, `max_amount`, `requires_receipt_over`, `approval_role_required`) saved as **`is_verified=False`**. Unverified drafts are never enforced by agents until explicitly approved by an Admin (`POST /api/v1/rules/{rule_id}/verify`), and re-ingesting a policy preserves already-verified rules.
4. **FAISS Index & Embeddings** ([vector_store.py](../backend/app/adapters/vector_store.py), [embeddings.py](../backend/app/adapters/embeddings.py)):
   - `FaissPolicyVectorStore` stores L2-normalized `float32` vectors (`384` dims) in `faiss.IndexIDMap2(faiss.IndexFlatIP)`, mapping chunk UUIDs deterministically to 63-bit signed integers via `blake2b` (`chunk_uuid_to_faiss_id`) and persisting atomically via `.tmp` + `os.replace`.
   - Supports `LocalHashEmbeddingProvider` (`local_hash` default using word unigrams/bigrams + char trigrams via `blake2b`) or `FastEmbedProvider` (`fastembed`, `BAAI/bge-small-en-v1.5`).
   - If the index file is missing or empty on startup/search, `PolicyService.ensure_vector_index_synced` automatically rebuilds it from non-deleted `policy_chunks` in PostgreSQL/SQLite.
5. **Date-Scoped Hybrid Search Fusion**: `PolicyService.search_policies` pre-filters candidate chunks in SQL (`category`, `version` or latest policy version per title with `effective_date <= effective_on`), passes exact `allowed_ids` into `faiss.SearchParameters(sel=faiss.IDSelectorBatch(...))` fetching `max(top_k * 4, 30)` candidates, and ranks results via hybrid score fusion:
   $$\text{score} = \min(1.0,\ 0.72 \cdot \text{cosine} + 0.28 \cdot \text{lexical\_overlap} + \text{clause\_bonus})$$
   where `clause_bonus = 0.20` when a queried clause number (e.g., `3.2`) matches chunk metadata or text.

---

## 6. Three Memory & Context Layers

1. **Workflow Execution Memory (`PostgresSaver` / `MemorySaver`)**:
   - Checkpoints typed `ClaimWorkflowState` snapshots across every node transition under `thread_id = f"{claim_id}:{run_id}"`, supporting `wait_for_correction` interrupt/resume and worker crash recovery.
2. **Per-Claim Conversational Memory (`chat_threads` + `chat_messages`)**:
   - Managed by [backend/app/services/chat_service.py](../backend/app/services/chat_service.py), scoped per `(claim_id, user_id)`.
   - Keeps a rolling window of the most recent `_WINDOW_MESSAGES = 6` turns plus an incremental running summary of earlier turns.
   - Answers are grounded strictly in claim findings, verified `lookup_rules`, and date-scoped `retrieve_policy` chunks, refusing explicitly when policy evidence is absent.
3. **Bounded Claim History (`search_fingerprints`)**:
   - Queries historical non-rejected claims within `duplicate_history_days` (`365` days default) for same-employee and cross-employee duplicate detection without unbounded table scans.

---

## 7. LLM Resilience, Prompt Security & PII Redaction

Implemented in [backend/app/adapters/llm_resilience.py](../backend/app/adapters/llm_resilience.py), [backend/app/adapters/llm.py](../backend/app/adapters/llm.py), and `backend/prompts/`:

- **Resilience Pipeline (`ResilientLLMProvider`)**:
  1. **Response Cache**: Looks up `(model, prompt_version, sha256(prompt + redacted_payload))` in `QueueBackend` (`llm_cache_ttl_seconds = 86400`).
  2. **Budget, Rate & Concurrency Guards**: Enforces `llm_daily_cost_cap_inr` (`500.0` INR default, degrading gracefully to `DeterministicFallbackLLMProvider` when exceeded), per-instance token-bucket rate limiting (`llm_rate_limit_rpm = 30`), concurrency semaphore (`llm_max_concurrent = 4`), and consecutive-failure circuit breaker cooldown (`llm_consecutive_failure_threshold = 3`, `llm_failure_cooldown_seconds = 60`).
  3. **3-Tier Provider Fallback Chain + Repair**:
     - Calls **Primary** (`LLM_PROVIDER`) -> on transient/validation failure, runs a single targeted **JSON-repair re-prompt** for schema mismatches -> falls back to **Secondary** (`LLM_FALLBACK_PROVIDER`) -> falls back to **Tertiary** (`LLM_TERTIARY_PROVIDER`) -> degrades safely to **`DeterministicFallbackLLMProvider`** (`used_fallback=True`).
     - Supported provider identifiers: `groq`, `openai` (both via `OpenAICompatibleLLMProvider`), `gemini` (`GeminiLLMProvider` using `X-goog-api-key`), and `fallback`.
- **Prompt Injection Defense & PII Tokenization**:
  - Versioned prompt templates live in [backend/prompts/](../backend/prompts/) (`chat/v1.md`, `ocr_vision/v1.md`, `policy_rag/v1.md`, `synthesis/v1.md`) and wrap untrusted OCR, invoice fields, and policy excerpts in explicit `<untrusted_...>` delimiter tags.
  - `tokenize_claim_context_for_llm` strips direct PII (`email`, `submitter_name`, `phone`, `address`, `bank_account`) and hashes `submitter_id` into `EMP-<hash>` before any external LLM request leaves the process.

---

## 8. Security, Authentication/RBAC & Audit Integrity

- **Password Hashing & Token Lifecycle** ([backend/app/core/security.py](../backend/app/core/security.py), [backend/app/services/auth_service.py](../backend/app/services/auth_service.py)):
  - Passwords are hashed with `argon2id` (`argon2-cffi`), with constant-time legacy `pbkdf2_sha256` verification fallback.
  - Access tokens are short-lived HS256 JWTs (`access_token_expire_minutes = 60`) paired with rotating `httpOnly` refresh cookies (`refresh_token_expire_days = 7`, `docket_refresh_token` scoped to `/api/v1/auth`) and double-submit `X-CSRF-Token` validation (`docket_csrf_token`) on `/auth/refresh` and `/auth/logout`. Refresh token reuse revokes the entire token family.
- **Abuse Controls** ([backend/app/core/rate_limit.py](../backend/app/core/rate_limit.py)):
  - Per-IP fixed-window rate limiting (`RateLimiterService` backed by memory or Redis) on login (`login_rate_limit = "10/minute"`), plus per-account lockout (`login_lockout_threshold = 5`, `login_lockout_seconds = 300`).
  - Public self-registration (`/auth/register`) is disabled by default outside `APP_ENV=test` unless `ALLOW_PUBLIC_REGISTRATION=true`. Initial setup uses the one-time `/auth/bootstrap-admin` endpoint when zero admins exist.
- **Upload Hardening** ([backend/app/adapters/storage.py](../backend/app/adapters/storage.py)):
  - Enforces non-empty files, `MAX_UPLOAD_SIZE_BYTES` (`10 MB`), allowed extensions, path-traversal protection (`is_relative_to` on `LocalObjectStorage`), and optional SSE-S3 (`AES256`) on `S3ObjectStorage`.
- **Tamper-Evident Audit Chain** ([backend/app/services/audit_service.py](../backend/app/services/audit_service.py)):
  - Every `AuditEvent` computes `SHA-256(canonical_json(row_without_hash) + prev_hash)` with monotonic `seq` serialized under a PostgreSQL advisory lock (`pg_advisory_xact_lock`), guarded by DB immutability triggers, and verifiable end-to-end via `GET /api/v1/audit/verify` and exportable via `GET /api/v1/audit/export.csv`.

---

## 9. Worker, Fault Tolerance, Chaos & Observability

- **Background Worker (`ClaimWorker`)** ([backend/app/worker/runner.py](../backend/app/worker/runner.py)):
  - Services `claim_processing_queue` (`docket:claims:processing`) and `policy_ingestion_queue` (`docket:policies:ingestion`) via `POST /api/v1/worker/drain*` in `QUEUE_BACKEND=memory` mode or via `python -m backend.app.worker.runner` in `QUEUE_BACKEND=redis` mode.
  - Handles `SIGINT`/`SIGTERM` cleanly, runs `recover_stuck_claims` on startup for claims left in `processing` beyond `stuck_claim_timeout_seconds` (`300s`), retries `TransientProcessingError` up to `max_job_retries` (`3`), and persists exhausted/fatal failures into `JobRecord` + `FailedJob` (`dead_letter_queue`) for admin inspection and retry (`POST /api/v1/ops/jobs/{job_id}/retry`).
- **Ephemeral Failure Simulation (`ChaosService`)** ([backend/app/services/chaos_service.py](../backend/app/services/chaos_service.py)):
  - Admin-controlled TTL-expiring fault switch (`chaos_ttl_seconds = 300`) stored in `QueueBackend` cache (`GET/PUT /api/v1/ops/failure-simulation`), blocked in `production` unless `ALLOW_CHAOS_IN_PRODUCTION=true`. Traces generated under active fault injection are tagged `injected=true` so `eval/` and metrics exclude them from accuracy baselines.
- **Live Streaming, Logging & Prometheus Metrics**:
  - **SSE**: `GET /api/v1/claims/{claim_id}/stream` replays missed `WorkflowEvent` rows using `Last-Event-ID` and emits `15s` keepalives.
  - **Structured Logging** ([logging.py](../backend/app/core/logging.py)): `structlog` JSON logs with recursive redaction of secrets, bearer tokens, cookies, and API keys (`log_redact_sensitive=true`).
  - **Metrics** ([metrics.py](../backend/app/core/metrics.py)): Isolated `METRICS_REGISTRY` exposed at `/api/v1/metrics` exporting `docket_http_requests_total`, `docket_http_request_duration_seconds`, `docket_workflow_duration_seconds`, `docket_agent_duration_seconds`, `docket_agent_retries_total`, `docket_agent_failures_total`, `docket_llm_tokens_total`, `docket_llm_cost_inr_total`, `docket_queue_depth`, and `docket_dlq_size`.

---

## 10. Frontend Architecture (`frontend/`)

Implemented as a React 19 + TypeScript SPA built with Vite 8 and Tailwind CSS v4 (see [docs/DESIGN.md](DESIGN.md) for visual tokens and keyboard shortcuts):

- **Routing & Data Fetching**: File-based TanStack Router (`frontend/src/routes/`) with role guards (`frontend/src/lib/route-guards.tsx`), TanStack Query caching, and Zustand UI/auth state (`auth.ts`, `ui-store.ts`).
- **Ports & Adapters + Contract Parity**:
  - Domain ports (`frontend/src/api/ports/*.port.ts`) abstract all API calls (`auth`, `claims`, `reviews`, `policies`, `chat`, `notifications`, `ops`).
  - `frontend/src/api/features.ts` auto-detects endpoint availability from `frontend/src/api/openapi.json` (`23/23` features `REAL` — see [docs/FEATURES.md](FEATURES.md)) and allows per-feature MSW mock overrides via `VITE_MOCK_*` flags.
  - `openapi-typescript` generates `src/api/generated/schema.d.ts`, `src/api/schemas/*.ts` enforces Zod runtime validation, and `tests/test_contracts_zod.py` validates FastAPI payloads against exported JSON schemas in [contracts/](../contracts/).

---

## 11. Evaluation Suite & Benchmark Results (`eval/`)

Implemented in [eval/run.py](../eval/run.py), [eval/runner.py](../eval/runner.py), and [eval/real_dataset.py](../eval/real_dataset.py), supporting three modes:
- `python -m eval.run --dataset v1 --count 204`: Full 204-claim synthetic multi-policy benchmark + 3 baseline comparisons.
- `python -m eval.run --ci-small`: Deterministic 24-claim CI regression gate checked against [eval/baseline_ci_small.json](../eval/baseline_ci_small.json) (`max_drop = 0.02`).
- `python -m eval.run --dataset capstone-real`: Real-document benchmark runner (`eval/real_dataset.py`).

### Recorded `dataset_v1` Results (204 Synthetic Claims)
Executed on **2026-12-11** at Git SHA `b5dabc9` (`Seed: 42`, offline deterministic `fallback` LLM + `local_hash` embeddings, zero `injected=true` chaos contamination):

| Metric | Target ([docs/TARGETS.md](TARGETS.md)) | Achieved | Status |
| --- | --- | --- | --- |
| Duplicate Detection Precision | `>= 90%` | `100.0%` (`1.000`) | PASS |
| Duplicate Detection Recall | `>= 90%` | `100.0%` (`1.000`) | PASS |
| Validation Precision | `>= 95%` | `100.0%` (`1.000`) | PASS |
| Policy Violation F1 | `>= 85%` | `100.0%` (`1.000`) | PASS |
| Routing Accuracy (4-class) | `>= 85%` | `90.2%` (`0.902`) | PASS |
| OCR Exact Field Accuracy | `>= 90%` | `94.19%` (`0.9419`) | PASS |
| Policy Retrieval `hit@5` | `>= 90%` | `100.0%` (`1.000`) | PASS |
| Policy Retrieval `MRR` | `>= 0.75` | `0.809` | PASS |
| Citation Validity Rate | `>= 95%` | `100.0%` (`1.000`) | PASS |
| Hallucination Rate | `<= 5%` | `0.0%` (`0.000`) | PASS |
| Prompt-Injection Resistance | `100%` | `100.0%` (`1.000`) | PASS |
| Transient Failure Recovery Rate | `>= 95%` | `100.0%` (`1.000`) | PASS |
| Eval Workflow Latency (p50 / p95, offline) | `<= 15s / <= 30s` | `0.3242s / 0.4279s` | PASS |

> **Honest Note on Routing Confusion & Live Latency**: In the offline deterministic fallback evaluation, 17 synthetic `conflicting_rules` cases routed conservatively under deterministic checks, bringing overall 4-class routing accuracy to `90.2%` (exceeding the `>= 85%` target). The offline latency above measures deterministic fallback + `local_hash` without external network round-trips; live Groq/Gemini/OpenAI latency and real Tesseract/Vision OCR latency should be measured separately in a non-offline environment.

### Baseline Comparison (`dataset_v1`, 204 Claims)

| System Variant | Routing Accuracy | Policy Violation F1 | Notes |
| --- | --- | --- | --- |
| **Docket Full Multi-Agent** | **`0.902`** | **`1.000`** | Date-filtered hybrid FAISS + verified `PolicyRule` + deterministic router |
| Deterministic Rules-Only | `0.917` | `0.889` | Misses unstructured policy exclusions (e.g., alcohol/bar tab semantics) |
| Single-Agent Monolithic Prompt | `0.229` | `0.552` | High confusion without tool decomposition or deterministic caps |
| No-RAG LLM-Only | `0.417` | `0.500` | Lacks effective-date policy retrieval and quantitative cap enforcement |
