# Docket System Architecture

> **Milestone**: B0–B7 Complete (Backend Hardening & Capstone Delivery)  
> **Target Deployment**: Single AWS EC2 `t3.large` (2 vCPU, 8 GB RAM, 30 GB gp3 EBS + 2 GB swap) running Docker Compose.

---

## 1. High-Level Topology & Design Principles

Docket separates **deterministic financial/policy correctness** from **bounded LLM judgment**:

- **Deterministic code handles correctness**: monetary arithmetic (`Decimal` / `NUMERIC(14,2)`), static FX normalization (`fx_rates`), duplicate detection (`sha256` document hash, exact fingerprints, `rapidfuzz` fuzzy vendor/amount similarity), `PolicyRule` cap enforcement, table-driven routing (`evaluate_routing_table`), state-machine transitions, and cryptographic audit chaining.
- **LLM + RAG handles unstructured policy judgment**: retrieving date-scoped policy clauses (`effective_on <= invoice_date`), drafting structured policy findings, and summarizing multi-agent verdicts — all strictly schema-validated via Pydantic v2 and verified verbatim against retrieved policy chunks.
- **Ports & Adapters**: LLM (`LLMProvider`), embeddings (`EmbeddingProvider`), vector index (`FaissPolicyVectorStore`), OCR (`OcrAdapter`), object storage (`ObjectStorageBackend`), and queues (`QueueBackend`) sit behind protocol/interface boundaries for deterministic offline testing with zero network or API keys.

```mermaid
flowchart LR
    U["Browser SPA (React + Zod)"] -->|"HTTPS / SSE (443)"| N["Nginx Reverse Proxy"]
    N -->|"/api/* & /stream & /chat"| API["FastAPI API Service"]
    N -->|"/"| FE["Nginx Frontend Container"]
    API -->|"SQLAlchemy / psycopg3"| PG["PostgreSQL 16 (Data + Audit Chain + Checkpoints)"]
    API -->|"Jobs & LLM Cache & Chaos Switch"| R["Redis 7"]
    API -->|"Presigned PUT/GET & Uploads (SSE-S3)"| S3["AWS S3 Private Bucket"]
    API -->|"Filtered Cosine Search"| F["FAISS IndexIDMap2 Volume"]
    W["ClaimWorker Process"] -->|"Consume Jobs / Recover Stuck"| R
    W -->|"LangGraph StateGraph + PostgresSaver"| PG
    W -->|"Fetch Originals"| S3
    W -->|"Embed & Retrieve Policy Chunks"| F
    W -->|"Bounded / Cached Structured Calls"| LLM["Primary -> Fallback LLM"]
```

---

## 2. LangGraph Multi-Agent Workflow (`ClaimWorkflowOrchestrator`)

Implemented in [backend/app/workflow/graph.py](../backend/app/workflow/graph.py), using typed `ClaimWorkflowState`:

```mermaid
flowchart TD
    S["START"] --> FETCH["fetch_from_s3 (Tool)"]
    FETCH --> OCR["ocr_extract (Tool)"]
    OCR --> NORM["normalize (Decimal + Static FX)"]
    NORM --> QG{"Quality Gate (confidence & required fields)"}
    QG -->|"Failed"| INT_QG["interrupt() -> needs_manual_correction"]
    INT_QG -->|"POST /claims/{id}/resume"| NORM
    QG -->|"Passed"| FANOUT["Parallel Fan-Out (LangGraph Super-Step)"]
    FANOUT --> VAL["Validation Agent (Decimal math + lookup_rules)"]
    FANOUT --> DUP["Duplicate Agent (search_fingerprints + doc hash + rapidfuzz)"]
    FANOUT --> RAG["Policy RAG Agent (date-filtered FAISS + LLM + verify_citation)"]
    VAL --> BARRIER["Fan-In Barrier (Typed AgentOutcome / AgentFailure)"]
    DUP --> BARRIER
    RAG --> BARRIER
    BARRIER --> SYN["Synthesis Agent (verdict summary + consistency check)"]
    SYN --> ROUTE["Deterministic Router (evaluate_routing_table)"]
    ROUTE --> HR["Human Review interrupt()"]
    HR -->|"approve / reject / escalate"| END_NODE["END (Audit Event + Decision)"]
    HR -->|"clarify -> POST /clarification-reply"| BARRIER
```

### Workflow Guarantees
1. **Durable Checkpointing**: `build_checkpointer` ([backend/app/workflow/checkpointer.py](../backend/app/workflow/checkpointer.py)) provisions `PostgresSaver` (`langgraph-checkpoint-postgres`) on PostgreSQL so paused quality-gate and human-review interrupts survive worker restarts; unit tests use `MemorySaver` on SQLite.
2. **Quality-Gate Interrupt & Resume**: Low-confidence OCR or missing required fields pause via LangGraph `interrupt()` and transition the claim to `needs_manual_correction`. After field fixes, `POST /api/v1/claims/{claim_id}/resume` resumes directly at `normalize` without re-running `fetch_from_s3` or `ocr_extract`.
3. **Parallel Barrier & Fault Isolation**: Each parallel branch catches failures cleanly as a typed `AgentFailure`. One degraded agent never discards findings from the remaining branches; instead, `evaluate_routing_table` ([backend/app/workflow/router.py](../backend/app/workflow/router.py)) deterministically forces human review rather than auto-approving.
4. **Live Observability**: Every node records a persistent `AgentRun` trace row (`tokens_in`, `tokens_out`, `cost_inr`, `model_used`, `prompt_version`, `used_fallback`, `cache_hit`, `retries`, `injected`, redacted `input_ref`/`output_ref`), emits an ordered `WorkflowEvent` row for `GET /api/v1/claims/{claim_id}/stream` (SSE with `Last-Event-ID` replay and 15s heartbeat), and writes structured logs (`docket.http`, `docket.tools`, `docket.llm_resilience`).

---

## 3. Three Memory & Context Layers

1. **Workflow Execution Memory (`PostgresSaver`)**:
   - Persists typed `ClaimWorkflowState` snapshots after every node transition across `thread_id = f"{claim_id}:{run_id}"`, enabling quality-gate resumption, clarification park/re-entry, and worker crash recovery.
2. **Per-Claim Conversational Memory (`chat_threads` + `chat_messages`)**:
   - Managed by [backend/app/services/chat_service.py](../backend/app/services/chat_service.py).
   - Scoped per `(claim_id, user_id)` in PostgreSQL with a rolling window of the most recent `_WINDOW_MESSAGES = 6` turns plus an incremental running summary of older turns.
   - Grounded strictly in verified claim findings, active `lookup_rules` caps, and date-scoped `retrieve_policy` citations; refuses explicitly (`"I can't find that in the policies..."`) when evidence is absent.
3. **Bounded Employee & Cross-Employee Claim History (`search_fingerprints`)**:
   - Implemented in [backend/app/agents/tools.py](../backend/app/agents/tools.py) and invoked by [backend/app/agents/duplicate_agent.py](../backend/app/agents/duplicate_agent.py).
   - Scans historical claims within a configured rolling day window for SHA-256 document hash matches, exact normalized fingerprints `(vendor, invoice_number, invoice_date, total_amount)`, cross-employee collisions, and `rapidfuzz` fuzzy vendor/amount similarities with field-level `DuplicateFieldDiff` details.

---

## 4. Named, Typed Agent Tools & Adapters

Every external side effect and deterministic helper runs through `_run_tool_logged` in [backend/app/agents/tools.py](../backend/app/agents/tools.py) with Pydantic input/output contracts, per-call timeouts, duration timing, and redacted arguments:

| Tool | Purpose | Key Safety / Contract Detail |
| --- | --- | --- |
| `fetch_from_s3` | Load uploaded invoice bytes | Thread timeout (`15s`), S3 key prefix containment |
| `ocr_extract` | Extract text, normalized fields, per-field confidence & 0-1 `bbox` | Text PDF (`pypdf`/`pdfplumber`) + raster `PyMuPDF`/Tesseract fallback + `ocr_timeout_seconds` per page |
| `search_fingerprints` | Exact, fuzzy (`rapidfuzz`), doc-hash, and cross-employee duplicate scan | Bounded employee history window + field diffs |
| `retrieve_policy` | Filtered cosine search over active policy chunks | FAISS over-fetches `4x k` before post-filtering by `category` and `effective_on <= claim_date`; startup rebuild from PostgreSQL `policy_chunks` if index missing |
| `lookup_rules` | Fetch verified numeric caps (`PolicyRule`) effective on `invoice_date` | Deterministic override over any LLM-extracted cap; conflicts flagged explicitly |
| `compute_totals` | Recompute subtotal + tax + total + static FX normalization | Pure `Decimal` math; static versioned `fx_rates` table |
| `verify_citation` | Verify LLM `cited_span` / excerpt exists verbatim in retrieved policy chunk | Unverified spans dropped/flagged; prevents citation hallucination |

---

## 5. Reliability, LLM Resilience & Security Controls

- **Error Taxonomy** ([backend/app/core/exceptions.py](../backend/app/core/exceptions.py)): Structured `{error: {code, message, details, request_id}}` envelope plus `X-Request-ID` header on all responses. `TransientProcessingError` triggers exponential backoff + jitter (`tenacity`) up to `max_job_retries` before writing a `FailedJob` DLQ record.
- **LLM Resilience Chain** ([backend/app/adapters/llm_resilience.py](../backend/app/adapters/llm_resilience.py)):
  1. Redis response cache lookup keyed by `(model, prompt_version, sha256(prompt + redacted_input))`.
  2. Token-bucket rate limit + provider concurrency semaphore + daily `LLM_DAILY_COST_CAP_INR` budget guard.
  3. Primary LLM call (`temperature=0.0`) -> Pydantic validation -> single targeted JSON-repair re-prompt on schema error -> secondary model fallback -> `DeterministicFallbackLLMProvider` safe degradation (`used_fallback=True`).
- **Prompt Injection Defense & PII Redaction**:
  - Untrusted OCR, invoice text, and policy excerpts are wrapped inside explicit `<untrusted_...>` delimiter blocks with versioned markdown templates (`backend/prompts/`).
  - `tokenize_claim_context_for_llm` strips direct PII (`email`, `submitter_name`, `phone`, `address`, `bank_account`) and hashes `submitter_id` into `EMP-<hash>` before external LLM calls.
  - LLMs possess **zero** write tools and cannot set final routes or approve claims (`evaluate_routing_table` is pure Python).
- **Tamper-Evident Audit Chain & Auth Security**:
  - `AuditEvent` rows compute `SHA-256(canonical_json(row_without_hash) + prev_hash)` serialized under PostgreSQL advisory lock/sequence, protected by PostgreSQL triggers/grants rejecting `UPDATE` and `DELETE`, verified via `GET /api/v1/audit/verify`.
  - Passwords hashed with `argon2id`; short-lived Bearer JWT paired with rotating httpOnly `SameSite=Strict` refresh cookies (reuse-detecting token families) and double-submit CSRF validation on `/auth/refresh` and `/auth/logout`.

---

## 6. Evaluation Results (`dataset_v1`, 204 Synthetic Claims)

Executed on **2026-12-11** at Git SHA `b5dabc9` (`Seed: 42`, offline deterministic `fallback` LLM + `local_hash` embeddings, zero `injected=true` chaos contamination) via `python -m eval.run --dataset v1 --count 204`:

| Metric | Target (`docs/TARGETS.md`) | Achieved | Status |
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

> **Honest Note on Routing Confusion & Live Latency**: In the offline deterministic fallback evaluation, 17 synthetic `conflicting_rules` cases routed conservatively under deterministic checks, bringing overall 4-class routing accuracy to `90.2%` (still exceeding the `>= 85%` target). The offline latency above measures deterministic fallback + `local_hash` without network LLM round-trips; live EC2 Gemini/OpenAI latency and real Tesseract/Poppler OCR must be recorded separately on the EC2 host.

### Baseline Comparison (`dataset_v1`, 204 Claims)

| System Variant | Routing Accuracy | Policy Violation F1 | Notes |
| --- | --- | --- | --- |
| **Docket Full Multi-Agent** | **`0.902`** | **`1.000`** | Date-filtered FAISS + verified `PolicyRule` + deterministic router |
| Deterministic Rules-Only | `0.917` | `0.889` | Misses unstructured policy exclusions (e.g., alcohol/bar tab semantics) |
| Single-Agent Monolithic Prompt | `0.229` | `0.552` | High confusion without tool decomposition or deterministic caps |
| No-RAG LLM-Only | `0.417` | `0.500` | Lacks effective-date policy retrieval and quantitative cap enforcement |
