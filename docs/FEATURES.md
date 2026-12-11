# Docket Frontend Feature Status

> Auto-generated from `frontend/src/api/features.ts` and `frontend/src/api/openapi.json` via `pnpm generate:docs`.

| Section | Feature | Auto-Detected Mode | Env Override | Required Endpoints | Notes |
| --- | --- | --- | --- | --- | --- |
| 5.1 | Login / logout & profile | **REAL** | `VITE_MOCK_AUTH` | `POST /api/v1/auth/login`<br/>`POST /api/v1/auth/register`<br/>`GET /api/v1/auth/me` | Real JWT bearer auth; logout clears in-memory session client-side. |
| 5.2 | RBAC (employee, reviewer, admin) | **REAL** | `VITE_MOCK_RBAC` | `POST /api/v1/auth/users` | Server enforces RBAC via require_roles; admin user provisioning exists. |
| 5.3 | Claim submission with document upload | **REAL** | `VITE_MOCK_CLAIM_SUBMIT` | `POST /api/v1/claims`<br/>`POST /api/v1/claims/{claim_id}/documents` | Multipart upload via POST /claims/{id}/documents; no S3 presigned PUT endpoint. |
| 5.4 | Claim list and detail | **REAL** | `VITE_MOCK_CLAIM_LIST_DETAIL` | `GET /api/v1/claims`<br/>`GET /api/v1/claims/{claim_id}`<br/>`GET /api/v1/reviews/queue` | Offset pagination only (limit/offset); extracted_records lacks per-field bbox. |
| 5.5 | Findings and citations | **REAL** | `VITE_MOCK_CLAIM_FINDINGS` | `GET /api/v1/claims/{claim_id}/findings` | Citations omit effectiveDate/excerpt directly on AgentFindingOut. |
| 5.6 | Document retrieval | **REAL** | `VITE_MOCK_DOCUMENT_RETRIEVAL` | `GET /api/v1/documents/{document_id}` | Streams document bytes with Bearer auth; no presigned download URL. |
| 5.7 | Human decision with reason | **REAL** | `VITE_MOCK_HUMAN_DECISION` | `POST /api/v1/reviews/claims/{claim_id}/decision`<br/>`GET /api/v1/reviews/claims/{claim_id}/decisions` | Supports approve, reject, request_clarification, and escalate with notes. |
| 5.8 | Policy upload, metadata & versions | **REAL** | `VITE_MOCK_POLICY_MANAGEMENT` | `POST /api/v1/policies`<br/>`GET /api/v1/policies`<br/>`GET /api/v1/policies/{policy_id}`<br/>`POST /api/v1/policies/{policy_id}/deactivate` | Full CRUD, version metadata, FAISS search, and deactivation supported. |
| 5.9 | Structured rules lookup & verification | **REAL** | `VITE_MOCK_STRUCTURED_RULES` | `GET /api/v1/rules`<br/>`POST /api/v1/rules`<br/>`PATCH /api/v1/rules/{rule_id}`<br/>`POST /api/v1/rules/{rule_id}/verify` | PATCH updates rules in place instead of creating a new rule version. |
| 5.10 | Audit events | **REAL** | `VITE_MOCK_AUDIT_EVENTS` | `GET /api/v1/audit/events` | Append-only events exist; AuditEventOut omits hash and prevHash. |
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
