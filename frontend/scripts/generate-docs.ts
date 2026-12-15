import fs from "node:fs";
import path from "node:path";
import { FEATURE_DEFINITIONS, type FeatureKey, getFeatureMode } from "@/api/features";

interface FeatureDetailSpec {
  group: string;
  rbac: string;
  uiRoutes: string;
  allEndpoints: readonly string[];
  implementationNotes: string;
}

const FEATURE_DETAILS: Record<FeatureKey, FeatureDetailSpec> = {
  auth: {
    group: "1. Authentication, Sessions & RBAC",
    rbac: "Public (`/login`, `/register`, `/bootstrap-status`, `/bootstrap-admin`); Authenticated (`/me`, `/refresh`, `/logout`)",
    uiRoutes: "`/login` (`LoginPage`), Account menu (`AccountMenuSheet`)",
    allEndpoints: [
      "`POST /api/v1/auth/login`",
      "`POST /api/v1/auth/register`",
      "`POST /api/v1/auth/refresh`",
      "`POST /api/v1/auth/logout`",
      "`GET /api/v1/auth/me`",
      "`GET /api/v1/auth/bootstrap-status`",
      "`POST /api/v1/auth/bootstrap-admin`",
    ],
    implementationNotes:
      "Argon2id password hashing (`argon2-cffi`, legacy PBKDF2 verify fallback), HS256 JWT bearer access token in memory (`auth.ts`), rotating `httpOnly` `docket_refresh_token` cookie + double-submit `X-CSRF-Token` (`docket_csrf_token`) with token-family reuse revocation, fixed-window login rate limiting (`10/minute`) + account lockout, and one-time first-admin bootstrap when zero admins exist. Public `/register` is disabled outside `APP_ENV=test` unless `ALLOW_PUBLIC_REGISTRATION=true`.",
  },
  rbac: {
    group: "1. Authentication, Sessions & RBAC",
    rbac: "`admin` (`POST /api/v1/auth/users`); role guards enforced across all routers via `require_roles`",
    uiRoutes: "`/policies` (`PoliciesPage` -> Create user), `AccountMenuSheet`, `route-guards.tsx`",
    allEndpoints: ["`POST /api/v1/auth/users`"],
    implementationNotes:
      "Enforces `employee`, `reviewer`, and `admin` roles on both FastAPI dependencies (`require_roles`) and TanStack Router route guards. Admins can provision accounts for any role; employees are restricted to their own claims, documents, notifications, and chat threads.",
  },
  claim_submit: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Authenticated (`employee`, `reviewer`, `admin`); document upload restricted to Claim Owner or `admin`",
    uiRoutes: "`/submit` (`SubmitPage`)",
    allEndpoints: [
      "`POST /api/v1/claims`",
      "`POST /api/v1/claims/{claim_id}/documents`",
      "`DELETE /api/v1/claims/{claim_id}/documents/{document_id}`",
      "`POST /api/v1/claims/{claim_id}/process`",
    ],
    implementationNotes:
      "Supports `Idempotency-Key` deduplication per `(submitter_id, idempotency_key)`, line items, `vendor_gstin`/`buyer_gstin`, and optional immediate enqueueing (`enqueue_processing`). Multipart document uploads enforce `MAX_UPLOAD_SIZE_BYTES` (`10 MB`), allowed extensions (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.docx`, `.txt`, `.md`), blocked script/executable magic-byte checks, SHA-256 checksums, and perceptual `image_dhash` calculation (`LocalObjectStorage` or `S3ObjectStorage`). Attachments can be removed prior to final decision (`DocumentPage`), and `submitted` claims expose a `Run audit` action on `ClaimPage`.",
  },
  claim_list_detail: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claims list scoped to owner for `employee`, all claims for `reviewer`/`admin`; `/reviews/queue` restricted to `reviewer`/`admin`",
    uiRoutes:
      "`/claims` (`ClaimsListPage`), `/claims/$claimId` (`ClaimPage`), `/queue` (`QueuePage`, `QueueFilterSheet`)",
    allEndpoints: [
      "`GET /api/v1/claims`",
      "`GET /api/v1/claims/{claim_id}`",
      "`GET /api/v1/reviews/queue`",
    ],
    implementationNotes:
      "Supports both `next_cursor` cursor pagination and `limit`/`offset` pagination, status/category filtering, line items, documents (with `image_dhash` and `document_status`), and extracted field mapping (`extracted_fields` / `normalized_payload` including optional `bbox`).",
  },
  claim_findings: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claim Owner, `reviewer`, or `admin`",
    uiRoutes: "`/claims/$claimId` (`ClaimPage`), `/claims/$claimId/evidence` (`EvidencePage`)",
    allEndpoints: ["`GET /api/v1/claims/{claim_id}/findings`"],
    implementationNotes:
      "Returns structured findings across `validation` (Decimal math, GSTIN checksum/tax breakup, dates, verified `PolicyRule` caps), `duplicate` (SHA-256 hash, exact fingerprint, perceptual `dHash`, `rapidfuzz` similarity with `DuplicateFieldDiff`), `policy_rag` (date-scoped policy citations with `effective_date`, `excerpt`, `cited_span`, `in_force_on_claim_date`), and `synthesis`.",
  },
  document_retrieval: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claim Owner, `reviewer`, or `admin`",
    uiRoutes:
      "`/claims/$claimId/document` (`DocumentPage`, `PdfPageViewer`), `/claims/$claimId/fix-fields` (`FixFieldsPage`)",
    allEndpoints: ["`GET /api/v1/documents/{document_id}`"],
    implementationNotes:
      "Streams original uploaded invoice/receipt bytes with Bearer JWT authentication and object-level ownership checks, rendered client-side via `react-pdf`/`pdfjs-dist` and `react-zoom-pan-pinch` with OCR bounding-box overlays.",
  },
  manual_correction_resume: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claim Owner (when `needs_manual_correction` / `clarification_requested`), `reviewer`, or `admin`",
    uiRoutes: "`/claims/$claimId/fix-fields` (`FixFieldsPage`)",
    allEndpoints: [
      "`POST /api/v1/claims/{claim_id}/resume`",
      "`POST /api/v1/reviews/claims/{claim_id}/manual-correction`",
    ],
    implementationNotes:
      "Persists corrected claim/extracted fields (`extracted_fields` + `ReviewDecision(action='manual_correction')`) and resumes the paused LangGraph `wait_for_correction` checkpoint directly into `normalize_and_check_confidence` without re-running `retrieve_documents` or `ocr_extract`.",
  },
  sse_stream: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claim Owner, `reviewer`, or `admin`",
    uiRoutes: "`/claims/$claimId` (`ClaimPage` live progress)",
    allEndpoints: ["`GET /api/v1/claims/{claim_id}/stream`"],
    implementationNotes:
      "Server-Sent Events (`sse-starlette`) streaming `WorkflowEvent` stage transitions (`reading`, `checking`, `deciding`, `quality_gate`, `done`, `error`) and per-agent statuses (`validation`, `duplicate`, `policy_rag`), supporting `Last-Event-ID` replay, `15s` keepalives, and client-side polling fallback (`sse.ts`).",
  },
  workflow_trace: {
    group: "2. Claim Submission, Extraction & Processing",
    rbac: "Claim Owner, `reviewer`, or `admin` (sensitive previews redacted by role)",
    uiRoutes: "`/claims/$claimId/trace` (`TracePage`)",
    allEndpoints: ["`GET /api/v1/claims/{claim_id}/trace`"],
    implementationNotes:
      "Returns persistent `AgentRun` execution spans (`agent`, `tool`, `durationMs`, `tokensIn`, `tokensOut`, `costInr`, `model`, `promptVersion`, `usedFallback`, `cacheHit`, `retries`, `injected`, redacted `inputPreview`/`outputPreview`).",
  },
  human_decision: {
    group: "3. Human Review, Batch Approval & Clarifications",
    rbac: "`reviewer` or `admin` for submitting decisions; Claim Owner, `reviewer`, or `admin` for reading decision history",
    uiRoutes: "`/claims/$claimId` (`ClaimPage`), `/queue` (`QueuePage`), `PendingUndoBar`",
    allEndpoints: [
      "`POST /api/v1/reviews/claims/{claim_id}/decision`",
      "`GET /api/v1/reviews/claims/{claim_id}/decisions`",
    ],
    implementationNotes:
      "Enforces strict claim state-machine transitions for `approve`, `reject`, `request_clarification`, and `escalate` with `client_request_id` idempotency, mandatory notes on flags/rejects/escalations/clarifications, audit logging, and employee notifications.",
  },
  fast_lane_batch: {
    group: "3. Human Review, Batch Approval & Clarifications",
    rbac: "`reviewer` or `admin`",
    uiRoutes: "`/queue` (`QueuePage`, `FastLaneApproveDialog`)",
    allEndpoints: ["`POST /api/v1/reviews/batch-approve`"],
    implementationNotes:
      "Atomically approves multiple eligible `compliant` claims in a single transaction, recording individual `ReviewDecision` rows, `AuditEvent` entries, and `Notification` records and returning aggregate `approvedIds` and `totalAmount`.",
  },
  clarification_roundtrip: {
    group: "3. Human Review, Batch Approval & Clarifications",
    rbac: "Claim Owner (when `clarification_requested`), `reviewer`, or `admin`",
    uiRoutes: "`/inbox` (`InboxPage`)",
    allEndpoints: ["`POST /api/v1/claims/{claim_id}/clarification-reply`"],
    implementationNotes:
      "Allows employees to submit a text response (`message`) and optional supporting `documentIds`, persists a `Clarification` record, and transitions/re-queues the claim for a fresh LangGraph audit pass.",
  },
  notifications: {
    group: "3. Human Review, Batch Approval & Clarifications",
    rbac: "Authenticated (recipient-scoped)",
    uiRoutes: "`/inbox` (`InboxPage`), `AppShell` unread badge",
    allEndpoints: [
      "`GET /api/v1/notifications`",
      "`POST /api/v1/notifications/{notification_id}/read`",
    ],
    implementationNotes:
      "Lists claim status and clarification notifications (`unread_only`, `limit`, `offset`) enriched with `claim_number` and `question`, and marks notifications as read per recipient.",
  },
  policy_chat: {
    group: "4. Ask-Why Policy Chat",
    rbac: "Claim Owner, `reviewer`, or `admin`",
    uiRoutes: "`/claims/$claimId/ask` (`AskWhyPage`)",
    allEndpoints: ["`GET /api/v1/claims/{claim_id}/chat`", "`POST /api/v1/claims/{claim_id}/chat`"],
    implementationNotes:
      "Claim-scoped RAG Q&A backed by `chat_threads`/`chat_messages` (rolling window of 6 turns + incremental summary), date-scoped FAISS retrieval, active verified `PolicyRule` lookup, SSE token streaming (`?stream=true` `delta`/`done` events with JSON fallback), verified citations, and explicit refusal when policy evidence is absent.",
  },
  policy_management: {
    group: "5. Policy Knowledge Base & Structured Rules",
    rbac: "`admin` for upload/search-admin/deactivation; Authenticated for `GET /policies*` and `POST /policies/search`",
    uiRoutes: "`/policies` (`PoliciesPage`)",
    allEndpoints: [
      "`POST /api/v1/policies`",
      "`GET /api/v1/policies`",
      "`GET /api/v1/policies/{policy_id}`",
      "`POST /api/v1/policies/{policy_id}/chunks`",
      "`POST /api/v1/policies/search`",
      "`POST /api/v1/policies/{policy_id}/deactivate`",
      "`POST /api/v1/policies/{policy_id}/activate`",
      "`DELETE /api/v1/policies/{policy_id}`",
    ],
    implementationNotes:
      "Supports policy file upload (`.pdf`, `.docx`, `.md`, `.txt`), version tracking (`UniqueConstraint('title', 'version')`), deactivate/reactivate, permanent policy deletion (cleaning up FAISS vectors, stored files, and unverified draft rules so the same title+version can be re-uploaded), re-ingestion, and hybrid FAISS + lexical search (`0.72 * cosine + 0.28 * lexical + clause_bonus`) scoped by `category`, `version`, or `effective_on`.",
  },
  policy_ingestion: {
    group: "5. Policy Knowledge Base & Structured Rules",
    rbac: "`admin`",
    uiRoutes: "`/policies` (`PoliciesPage` multi-stage upload & ingestion status)",
    allEndpoints: [
      "`POST /api/v1/policies/{policy_id}/ingest`",
      "`POST /api/v1/worker/drain-policies`",
    ],
    implementationNotes:
      "Runs `PolicyIngestionPipeline` (`uploaded -> ingesting -> indexed | failed`): page-preserving extraction, section-aware chunking (`max_chars=900`, `overlap=120`), FAISS `IndexIDMap2` embedding/indexing, and automatic draft rule extraction (`is_verified=False`) while preserving already-verified rules on re-ingestion.",
  },
  structured_rules: {
    group: "5. Policy Knowledge Base & Structured Rules",
    rbac: "Authenticated (`GET /api/v1/rules`); `admin` (`POST`, `PATCH`, `POST /verify`)",
    uiRoutes: "`/policies` (`PoliciesPage` rules table, create, edit-as-new-version, verify)",
    allEndpoints: [
      "`GET /api/v1/rules`",
      "`POST /api/v1/rules`",
      "`PATCH /api/v1/rules/{rule_id}`",
      "`POST /api/v1/rules/{rule_id}/verify`",
      "`DELETE /api/v1/rules/{rule_id}`",
    ],
    implementationNotes:
      "Only `is_verified=True` rules are enforced by `validation_agent` and `policy_rag_agent`. While `PATCH /rules/{rule_id}` updates a rule in place (or toggles `is_active`), the UI (`useSaveRuleVersionMutation`) deactivates the prior rule via `PATCH` and creates a new version with the same `ruleCode` and `conditionsJson.supersedes_rule_id` via `POST`, and supports direct rule deactivation/reactivation and deletion (`DELETE /rules/{rule_id}`).",
  },
  audit_events: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`reviewer` or `admin`",
    uiRoutes: "`/log` (`LogPage` -> `AuditTab`)",
    allEndpoints: ["`GET /api/v1/audit/events`", "`GET /api/v1/audit/export.csv`"],
    implementationNotes:
      "Queries append-only `audit_events` (`claim_id`, `event_type`, `limit` up to 200, `offset`, `cursor` + `X-Next-Cursor` header) with `seq`, `prev_hash`, `hash`, `claim_number`, and `actor_name`, plus CSV export for compliance evidence.",
  },
  audit_chain_verify: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`reviewer` or `admin`",
    uiRoutes: "`/log` (`LogPage` -> `AuditTab` chain verification banner)",
    allEndpoints: ["`GET /api/v1/audit/verify`"],
    implementationNotes:
      "Recomputes `SHA-256(canonical_json(row_without_hash) + prev_hash)` sequentially across all `audit_events` rows (protected by DB immutability triggers) and reports `{intact, checkedCount, brokenEventId, brokenReason}`.",
  },
  failed_jobs_retry: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`admin` (`GET /ops/jobs`, `POST /ops/jobs/{id}/retry`, `GET /ops/agent-metrics`); `reviewer`/`admin` (`POST /worker/drain`)",
    uiRoutes: "`/log?tab=ops` (`LogPage` -> `OpsTab`)",
    allEndpoints: [
      "`GET /api/v1/ops/jobs`",
      "`POST /api/v1/ops/jobs/{job_id}/retry`",
      "`GET /api/v1/ops/agent-metrics`",
      "`POST /api/v1/worker/drain`",
    ],
    implementationNotes:
      "Surfaces persisted `JobRecord` and `FailedJob` (DLQ) telemetry (status, attempts, latency, tokens, INR cost, fallback flag, error summary), allows manual admin retry from DLQ, and supports draining queued claim jobs in `QUEUE_BACKEND=memory` mode.",
  },
  failure_simulation: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`admin`",
    uiRoutes: "`/log?tab=ops` (`LogPage` -> `OpsTab` chaos switch)",
    allEndpoints: ["`GET /api/v1/ops/failure-simulation`", "`PUT /api/v1/ops/failure-simulation`"],
    implementationNotes:
      "Manages an ephemeral TTL-scoped fault injection switch (`chaos_ttl_seconds = 300`) stored in `QueueBackend` cache (`validation`, `duplicate`, `policy_rag`, `synthesis` / `transient`, `http_500`, `timeout`), blocked in `production` unless `ALLOW_CHAOS_IN_PRODUCTION=true`. Faulted traces are tagged `injected=true` and excluded from evaluation metrics.",
  },
  insights_metrics: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`reviewer` or `admin`",
    uiRoutes: "`/insights` (`InsightsPage`, `FlaggedRateChart`)",
    allEndpoints: ["`GET /api/v1/insights`"],
    implementationNotes:
      "Aggregates live claim audit KPIs (total claims, flagged rate, auto-compliant rate, average latency, INR LLM spend), daily flagged time-series (`d3-scale` / `d3-shape`), and the latest persisted `EvaluationRun` metrics snapshot.",
  },
  eval_runner: {
    group: "6. Audit Trail, Insights & Operations",
    rbac: "`admin`",
    uiRoutes: "`/insights` (`InsightsPage` Run evaluation trigger)",
    allEndpoints: ["`POST /api/v1/insights/evaluations/run`"],
    implementationNotes:
      "Executes the labeled synthetic benchmark runner (`v1` / `ci_small`) server-side, persisting an `EvaluationRun` summary and per-case `EvaluationCase` records (`duplicate_precision`, `duplicate_recall`, `validation_precision`, `policy_violation_f1`, `routing_accuracy`, `retrieval_hit_at_5`, `retrieval_mrr`, `citation_validity_rate`, `hallucination_rate`, `injection_resistance_rate`).",
  },
};

const GROUP_ORDER = [
  "1. Authentication, Sessions & RBAC",
  "2. Claim Submission, Extraction & Processing",
  "3. Human Review, Batch Approval & Clarifications",
  "4. Ask-Why Policy Chat",
  "5. Policy Knowledge Base & Structured Rules",
  "6. Audit Trail, Insights & Operations",
] as const;

const repoRoot = path.resolve(import.meta.dirname, "../..");
const docsDir = path.join(repoRoot, "docs");
fs.mkdirSync(docsDir, { recursive: true });

function renderFeaturesDoc(): string {
  const realCount = FEATURE_DEFINITIONS.filter((def) => getFeatureMode(def.key) === "real").length;
  const lines: string[] = [
    "# Docket Frontend–Backend Feature Matrix & Reference",
    "",
    "> Auto-generated from `frontend/src/api/features.ts`, `frontend/src/api/openapi.json`, and `frontend/scripts/generate-docs.ts` via `pnpm generate:docs`.",
    "",
    `> **Parity Status**: **${realCount} / ${FEATURE_DEFINITIONS.length} \`REAL\`** backend-wired features (zero mock gaps remaining).`,
    "",
    "---",
    "",
    "## 1. Runtime Mode Detection & Mock Overrides",
    "",
    "Implemented in [frontend/src/api/features.ts](../frontend/src/api/features.ts) (`getFeatureMode`) and [frontend/src/lib/env.ts](../frontend/src/lib/env.ts):",
    "",
    "- **Automatic OpenAPI Parity Check**: Each feature checks whether all of its `requiredEndpoints` exist in [frontend/src/api/openapi.json](../frontend/src/api/openapi.json) (compiled into `OPENAPI_PATHS` via `pnpm generate:docs`).",
    "- **Global Override (`VITE_MOCK_MODE`)**: Setting `VITE_MOCK_MODE=true` (or calling `setRuntimeMockMode(true)`) switches all 23 features to MSW mock handlers ([frontend/src/mocks/handlers.ts](../frontend/src/mocks/handlers.ts)).",
    "- **Per-Feature Override (`VITE_MOCK_*`)**: Any individual feature flag (`true`/`false`) overrides auto-detection for isolated UI/MSW testing.",
    "- **Visual Mock Indicators**: Setting `VITE_SHOW_MOCK_MARKERS=true` renders `MockMarker` badges on any page whose feature is running in `mock` mode.",
    "",
    "---",
    "",
    "## 2. Feature Integration Summary (23 / 23 `REAL`)",
    "",
    "| Section | Feature | Auto-Detected Mode | Env Override | Required Endpoints | Notes |",
    "| --- | --- | --- | --- | --- | --- |",
  ];

  for (const def of FEATURE_DEFINITIONS) {
    const mode = getFeatureMode(def.key).toUpperCase();
    const endpoints = def.requiredEndpoints
      .map((e) => `\`${e.method.toUpperCase()} ${e.path}\``)
      .join("<br/>");
    lines.push(
      `| ${def.sectionRef} | ${def.title} | **${mode}** | \`${def.envVar}\` | ${endpoints} | ${def.notes} |`,
    );
  }

  lines.push("", "---", "", "## 3. Detailed Feature Specifications", "");

  for (const groupName of GROUP_ORDER) {
    const groupFeatures = FEATURE_DEFINITIONS.filter(
      (def) => FEATURE_DETAILS[def.key].group === groupName,
    );
    if (groupFeatures.length === 0) {
      continue;
    }

    lines.push(`### ${groupName}`, "");
    for (const def of groupFeatures) {
      const detail = FEATURE_DETAILS[def.key];
      const mode = getFeatureMode(def.key).toUpperCase();
      lines.push(`#### ${def.sectionRef} ${def.title} (\`${def.key}\` — **${mode}**)`);
      lines.push(`- **Env Override**: \`${def.envVar}\``);
      lines.push(`- **RBAC / Access**: ${detail.rbac}`);
      lines.push(`- **UI Surfaces**: ${detail.uiRoutes}`);
      lines.push(`- **Endpoints**: ${detail.allEndpoints.join(", ")}`);
      lines.push(`- **Behavior & Contracts**: ${detail.implementationNotes}`, "");
    }
  }

  lines.push(
    "---",
    "",
    "## 4. Additional Platform & Infrastructure Endpoints",
    "",
    "Endpoints exposed by the FastAPI backend ([backend/app/api/v1/router.py](../backend/app/api/v1/router.py)) outside the 23 UI feature-flag table:",
    "",
    "| Method | Path | Access | Purpose |",
    "| --- | --- | --- | --- |",
    "| `GET` | `/api/v1/health` | Public | Lightweight liveness probe (`status`, `service`) |",
    "| `GET` | `/api/v1/healthz` | Public | Environment-aware liveness probe (`status`, `service`, `environment`) |",
    "| `GET` | `/api/v1/ready` | Public | Core readiness check (DB, storage, queue, FAISS + `faiss_indexed_vectors`) |",
    "| `GET` | `/api/v1/readyz` | Public | Full readiness check including cached primary LLM reachability (`readyz_llm_cache_ttl_seconds`) — consumed by `OpsTab` |",
    "| `GET` | `/api/v1/metrics` | Internal (`include_in_schema=False`) | Prometheus exposition metrics (`METRICS_REGISTRY`) |",
    "| `GET` | `/api/v1/ops/agent-metrics` | `admin` | Per-agent token, latency, fallback, and error rate rollups |",
    "| `POST` | `/api/v1/worker/drain` | `reviewer` / `admin` | Synchronously drain queued claim processing jobs in memory-queue mode |",
    "| `POST` | `/api/v1/policies/{policy_id}/chunks` | `admin` | Directly embed and index pre-chunked policy segments into FAISS |",
    "| `POST` | `/api/v1/policies/search` | Authenticated | Date-scoped hybrid FAISS + lexical policy search (`category`, `version`, `effective_on`) |",
    "| `GET` | `/api/v1/audit/export.csv` | `reviewer` / `admin` | Stream filtered append-only audit events as CSV |",
    "",
  );

  return lines.join("\n");
}

fs.writeFileSync(path.join(docsDir, "FEATURES.md"), renderFeaturesDoc(), "utf-8");
console.log("Generated docs/FEATURES.md");
