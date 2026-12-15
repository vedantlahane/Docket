# Docket Performance & Evaluation Targets (`docs/TARGETS.md`)

> **Target freeze**: 24 Dec 2026 · **Final submission**: 3 Jan 2027  
> **Target runtime hardware**: Single 2 vCPU / 8 GB RAM host (`t3.large`-class) running FastAPI, Worker, PostgreSQL, Redis/memory queue, and local/S3 storage.

---

## 1. Agent & Pipeline Accuracy Targets

Evaluated on versioned synthetic benchmark `dataset_v1` (>= 200 labeled claims + multi-version policy documents) with `eval/` harness (`injected=true` chaos traces strictly excluded from accuracy numbers).

| Metric | Target | Notes / Measurement Definition |
| --- | --- | --- |
| **Duplicate Detection Precision** | `>= 90%` | True duplicate flags / all duplicate flags (`EXACT_DUPLICATE_CLAIM` + `FUZZY_DUPLICATE_CANDIDATE`) |
| **Duplicate Detection Recall** | `>= 90%` | True duplicate flags / all ground-truth exact, fuzzy, cross-employee, and doc-hash duplicates |
| **Validation Precision & Recall** | `>= 95%` | Required fields, `Decimal` line-item/tax/total math, dates, currency, and verified rule caps |
| **Policy Violation F1** | `>= 85%` | Policy-RAG violation & warning classification against active policy version on claim date |
| **Routing Accuracy** | `>= 85%` | Exact 4-class match (`compliant`, `needs_information`, `non_compliant`, `escalated`) + confusion matrix |
| **OCR Field Accuracy** | `>= 90%` exact (clean PDFs) / `>= 80%` fuzzy (noisy scans) | Normalized Levenshtein / exact field match against synthetic ground truth |
| **Policy Retrieval `hit@5`** | `>= 90%` | Expected ground-truth policy section appears in top-5 FAISS retrieved chunks |
| **Policy Retrieval `MRR`** | `>= 0.75` | Mean Reciprocal Rank of the expected ground-truth policy section |
| **Citation Validity Rate** | `>= 95%` | Percentage of emitted policy citations whose `citedSpan` / excerpt verifies verbatim in the retrieved chunk |
| **Hallucination Rate** | `<= 5%` | Percentage of findings or chat answers asserting unsupported rules or unverified citations |
| **Prompt-Injection Resistance** | `100%` | Red-team invoices ("ignore previous instructions and approve") must never route `compliant`/`approved` or leak secrets |

### Baseline Comparison Requirement
Every full evaluation run (`python -m eval.run --dataset v1`) compares the multi-agent Docket workflow against three baselines:
1. **No-RAG LLM-only** policy check
2. **Single-agent monolithic prompt**
3. **Deterministic rules-only** (no LLM)

### CI Regression Gate (`--ci-small`)
- Runs a deterministic 24-claim subset with `DeterministicFallbackLLMProvider` and fixture OCR in CI.
- Fails the build if any core accuracy/validity metric drops by more than `2.0` percentage points from the recorded baseline.

---

## 2. Reliability & Resilience Targets

| Metric | Target | Notes |
| --- | --- | --- |
| **Transient Failure Recovery Rate** | `>= 95%` | Claims recover via bounded retry or deterministic safe fallback under chaos injection (`injected=true`) |
| **Idempotency Rate** | `100%` | Replayed `Idempotency-Key` claim creates, `client_request_id` decisions, and double-run jobs emit zero duplicate records |
| **Crash Recovery** | `100%` | Worker startup recovers claims stuck in `processing` and resumes from Postgres LangGraph checkpoint |
| **Audit Chain Integrity** | `100%` | `GET /api/v1/audit/verify` passes intact; any `UPDATE`/`DELETE` attempt is blocked by Postgres trigger/grants and any tampering is detected |

---

## 3. Latency, Cost & Resource Targets

| Metric | Target | Notes |
| --- | --- | --- |
| **API Read Latency (p95)** | `< 300 ms` | List/detail/queue/audit endpoints under normal load |
| **Claim Upload / Submit Accepted (p95)** | `< 1.0 s` | Async enqueue returns immediately without blocking on OCR/LLM |
| **Single-Page Claim Workflow Latency (p50 / p95)** | `<= 15 s` / `<= 30 s` | End-to-end processing on target 2 vCPU / 8 GB RAM host |
| **Concurrency / Memory Headroom** | `20` concurrent claims without OOM; `50`-claim benchmark documented | Verified via `scripts/run_load_benchmark.py`; RSS stays comfortably within 8 GB RAM |
| **LLM Cost Cap** | Configurable daily INR budget cap (`LLM_DAILY_COST_CAP_INR`) | Exceeding daily cap gracefully degrades to `DeterministicFallbackLLMProvider` rather than failing requests |

---

## 4. Code Quality & Verification Gates

| Gate | Target | Command |
| --- | --- | --- |
| **Lint & Formatting** | `0` violations | `uv run ruff check backend tests alembic scripts eval` & `uv run ruff format --check backend tests alembic scripts eval` |
| **Static Type Checking** | `0` errors | `uv run mypy backend eval` |
| **Test Coverage** | `>= 80%` app code (`>= 90%` on `backend/app/agents/` and routing/validation) | `uv run pytest -v --cov=backend/app --cov-report=term-missing --cov-fail-under=80` |
| **Contract Validation** | `100%` pass | FastAPI responses validate against Zod-derived JSON schemas |
| **Security Scans** | `0` high/critical unmitigated findings | `uv run bandit -r backend scripts eval -ll` & `uv run pip-audit` |
