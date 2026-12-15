import { useSyncExternalStore } from "react";
import { OPENAPI_PATHS } from "@/api/generated/openapi-paths";
import { env, isFlagEnabled, readFeatureEnvOverride } from "@/lib/env";

let runtimeMockModeOverride: boolean | null = null;
const mockOverrideListeners = new Set<() => void>();

export function setRuntimeMockMode(enabled: boolean | null): void {
  runtimeMockModeOverride = enabled;
  for (const listener of mockOverrideListeners) {
    listener();
  }
}

function getRuntimeMockMode(): boolean | null {
  return runtimeMockModeOverride;
}

function subscribeRuntimeMockMode(callback: () => void): () => void {
  mockOverrideListeners.add(callback);
  return () => {
    mockOverrideListeners.delete(callback);
  };
}

export function useRuntimeMockMode(): boolean | null {
  return useSyncExternalStore(subscribeRuntimeMockMode, getRuntimeMockMode, getRuntimeMockMode);
}

export type FeatureMode = "real" | "mock";

export type FeatureKey =
  | "auth"
  | "rbac"
  | "claim_submit"
  | "claim_list_detail"
  | "claim_findings"
  | "document_retrieval"
  | "human_decision"
  | "policy_management"
  | "structured_rules"
  | "audit_events"
  | "notifications"
  | "policy_ingestion"
  | "sse_stream"
  | "manual_correction_resume"
  | "clarification_roundtrip"
  | "policy_chat"
  | "workflow_trace"
  | "failed_jobs_retry"
  | "failure_simulation"
  | "insights_metrics"
  | "eval_runner"
  | "audit_chain_verify"
  | "fast_lane_batch";

interface EndpointRequirement {
  method: "get" | "post" | "put" | "patch" | "delete";
  path: string;
}

export interface FeatureDefinition {
  key: FeatureKey;
  title: string;
  envVar: string;
  sectionRef: string;
  requiredEndpoints: readonly EndpointRequirement[];
  backendReady: boolean;
  notes: string;
}

function hasOpenApiEndpoint(method: EndpointRequirement["method"], path: string): boolean {
  const methods = OPENAPI_PATHS[path];
  if (!methods) {
    return false;
  }
  return methods.includes(method);
}

export const FEATURE_DEFINITIONS: readonly FeatureDefinition[] = [
  {
    key: "auth",
    title: "Login / logout & profile",
    envVar: "VITE_MOCK_AUTH",
    sectionRef: "5.1",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/auth/login" },
      { method: "post", path: "/api/v1/auth/register" },
      { method: "get", path: "/api/v1/auth/me" },
    ],
    backendReady: true,
    notes:
      "JWT bearer auth with rotating httpOnly refresh + CSRF cookies; logout revokes session and clears client state.",
  },
  {
    key: "rbac",
    title: "RBAC (employee, reviewer, admin)",
    envVar: "VITE_MOCK_RBAC",
    sectionRef: "5.2",
    requiredEndpoints: [{ method: "post", path: "/api/v1/auth/users" }],
    backendReady: true,
    notes: "Server enforces RBAC via require_roles; admin user provisioning exists.",
  },
  {
    key: "claim_submit",
    title: "Claim submission with document upload",
    envVar: "VITE_MOCK_CLAIM_SUBMIT",
    sectionRef: "5.3",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/claims" },
      { method: "post", path: "/api/v1/claims/{claim_id}/documents" },
    ],
    backendReady: true,
    notes: "Multipart upload via POST /claims/{id}/documents; no S3 presigned PUT endpoint.",
  },
  {
    key: "claim_list_detail",
    title: "Claim list and detail",
    envVar: "VITE_MOCK_CLAIM_LIST_DETAIL",
    sectionRef: "5.4",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/claims" },
      { method: "get", path: "/api/v1/claims/{claim_id}" },
      { method: "get", path: "/api/v1/reviews/queue" },
    ],
    backendReady: true,
    notes:
      "Supports cursor (next_cursor) and offset pagination (limit/offset); per-field bbox is mapped from extracted_fields/normalized_payload.",
  },
  {
    key: "claim_findings",
    title: "Findings and citations",
    envVar: "VITE_MOCK_CLAIM_FINDINGS",
    sectionRef: "5.5",
    requiredEndpoints: [{ method: "get", path: "/api/v1/claims/{claim_id}/findings" }],
    backendReady: true,
    notes:
      "AgentFindingOut includes citations JSON with effective_date, excerpt, cited_span, and in_force_on_claim_date.",
  },
  {
    key: "document_retrieval",
    title: "Document retrieval",
    envVar: "VITE_MOCK_DOCUMENT_RETRIEVAL",
    sectionRef: "5.6",
    requiredEndpoints: [{ method: "get", path: "/api/v1/documents/{document_id}" }],
    backendReady: true,
    notes: "Streams document bytes with Bearer auth; no presigned download URL.",
  },
  {
    key: "human_decision",
    title: "Human decision with reason",
    envVar: "VITE_MOCK_HUMAN_DECISION",
    sectionRef: "5.7",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/reviews/claims/{claim_id}/decision" },
      { method: "get", path: "/api/v1/reviews/claims/{claim_id}/decisions" },
    ],
    backendReady: true,
    notes: "Supports approve, reject, request_clarification, and escalate with notes.",
  },
  {
    key: "policy_management",
    title: "Policy upload, metadata & versions",
    envVar: "VITE_MOCK_POLICY_MANAGEMENT",
    sectionRef: "5.8",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/policies" },
      { method: "get", path: "/api/v1/policies" },
      { method: "get", path: "/api/v1/policies/{policy_id}" },
      { method: "post", path: "/api/v1/policies/{policy_id}/deactivate" },
    ],
    backendReady: true,
    notes:
      "Policy upload, listing, metadata, version tracking, FAISS search, and deactivation supported.",
  },
  {
    key: "structured_rules",
    title: "Structured rules lookup & verification",
    envVar: "VITE_MOCK_STRUCTURED_RULES",
    sectionRef: "5.9",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/rules" },
      { method: "post", path: "/api/v1/rules" },
      { method: "patch", path: "/api/v1/rules/{rule_id}" },
      { method: "post", path: "/api/v1/rules/{rule_id}/verify" },
    ],
    backendReady: true,
    notes: "PATCH updates rules in place instead of creating a new rule version.",
  },
  {
    key: "audit_events",
    title: "Audit events",
    envVar: "VITE_MOCK_AUDIT_EVENTS",
    sectionRef: "5.10",
    requiredEndpoints: [{ method: "get", path: "/api/v1/audit/events" }],
    backendReady: true,
    notes: "Append-only events exist; AuditEventOut exposes prev_hash and hash.",
  },
  {
    key: "notifications",
    title: "Employee notifications",
    envVar: "VITE_MOCK_NOTIFICATIONS",
    sectionRef: "5.11",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/notifications" },
      { method: "post", path: "/api/v1/notifications/{notification_id}/read" },
    ],
    backendReady: true,
    notes: "Real notification listing and mark-read endpoints exist.",
  },
  {
    key: "policy_ingestion",
    title: "Policy ingestion status & rule verify",
    envVar: "VITE_MOCK_POLICY_INGESTION",
    sectionRef: "5.12",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/policies/{policy_id}/ingest" },
      { method: "post", path: "/api/v1/worker/drain-policies" },
    ],
    backendReady: true,
    notes: "Policy status transitions (uploaded/ingesting/indexed/failed) are real.",
  },
  {
    key: "sse_stream",
    title: "Live workflow status stream (SSE)",
    envVar: "VITE_MOCK_SSE_STREAM",
    sectionRef: "5.13",
    requiredEndpoints: [{ method: "get", path: "/api/v1/claims/{claim_id}/stream" }],
    backendReady: true,
    notes: "Real SSE workflow events with Last-Event-ID replay and 15s keepalive.",
  },
  {
    key: "manual_correction_resume",
    title: "Manual correction + bbox + resume",
    envVar: "VITE_MOCK_MANUAL_CORRECTION_RESUME",
    sectionRef: "5.14",
    requiredEndpoints: [
      { method: "post", path: "/api/v1/reviews/claims/{claim_id}/manual-correction" },
      { method: "post", path: "/api/v1/claims/{claim_id}/resume" },
    ],
    backendReady: true,
    notes: "Manual field correction persists normalized fields and resumes LangGraph checkpoint.",
  },
  {
    key: "clarification_roundtrip",
    title: "Clarification reply round-trip",
    envVar: "VITE_MOCK_CLARIFICATION_ROUNDTRIP",
    sectionRef: "5.15",
    requiredEndpoints: [{ method: "post", path: "/api/v1/claims/{claim_id}/clarification-reply" }],
    backendReady: true,
    notes: "Employee text and supporting document reply transitions claim back to review.",
  },
  {
    key: "policy_chat",
    title: "Policy chat (Why was this flagged?)",
    envVar: "VITE_MOCK_POLICY_CHAT",
    sectionRef: "5.16",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/claims/{claim_id}/chat" },
      { method: "post", path: "/api/v1/claims/{claim_id}/chat" },
    ],
    backendReady: true,
    notes: "Claim-scoped RAG chat with Postgres windowed memory and verified citations.",
  },
  {
    key: "workflow_trace",
    title: "Workflow trace timeline",
    envVar: "VITE_MOCK_WORKFLOW_TRACE",
    sectionRef: "5.17",
    requiredEndpoints: [{ method: "get", path: "/api/v1/claims/{claim_id}/trace" }],
    backendReady: true,
    notes: "Per-step AgentRun execution trace with redacted previews for reviewers/admins.",
  },
  {
    key: "failed_jobs_retry",
    title: "Failed jobs list and retry (DLQ)",
    envVar: "VITE_MOCK_FAILED_JOBS_RETRY",
    sectionRef: "5.18",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/ops/jobs" },
      { method: "post", path: "/api/v1/ops/jobs/{job_id}/retry" },
    ],
    backendReady: true,
    notes: "Worker/DLQ jobs telemetry listing and admin manual job retry.",
  },
  {
    key: "failure_simulation",
    title: "Admin failure simulation switch",
    envVar: "VITE_MOCK_FAILURE_SIMULATION",
    sectionRef: "5.19",
    requiredEndpoints: [
      { method: "get", path: "/api/v1/ops/failure-simulation" },
      { method: "put", path: "/api/v1/ops/failure-simulation" },
    ],
    backendReady: true,
    notes: "Ephemeral TTL-scoped admin fault injection with injected=true trace tagging.",
  },
  {
    key: "insights_metrics",
    title: "Insights KPIs & evaluation metrics",
    envVar: "VITE_MOCK_INSIGHTS_METRICS",
    sectionRef: "5.20",
    requiredEndpoints: [{ method: "get", path: "/api/v1/insights" }],
    backendReady: true,
    notes: "Aggregate audit KPIs, daily flagged series, and evaluation snapshot.",
  },
  {
    key: "eval_runner",
    title: "Admin evaluation runner",
    envVar: "VITE_MOCK_EVAL_RUNNER",
    sectionRef: "5.21",
    requiredEndpoints: [{ method: "post", path: "/api/v1/insights/evaluations/run" }],
    backendReady: true,
    notes: "Labeled benchmark evaluation runner persisting EvaluationRun and case metrics.",
  },
  {
    key: "audit_chain_verify",
    title: "Audit hash chain verification",
    envVar: "VITE_MOCK_AUDIT_CHAIN_VERIFY",
    sectionRef: "5.22",
    requiredEndpoints: [{ method: "get", path: "/api/v1/audit/verify" }],
    backendReady: true,
    notes: "Append-only SHA-256 hash chain verification across all audit events.",
  },
  {
    key: "fast_lane_batch",
    title: "Fast-lane batch approval",
    envVar: "VITE_MOCK_FAST_LANE_BATCH",
    sectionRef: "5.23",
    requiredEndpoints: [{ method: "post", path: "/api/v1/reviews/batch-approve" }],
    backendReady: true,
    notes: "Atomic fast-lane batch approval for compliant claims.",
  },
];

const FEATURE_MAP = new Map<FeatureKey, FeatureDefinition>(
  FEATURE_DEFINITIONS.map((def) => [def.key, def]),
);

export function getFeatureMode(key: FeatureKey): FeatureMode {
  if (runtimeMockModeOverride === true || isFlagEnabled(env.VITE_MOCK_MODE)) {
    return "mock";
  }
  if (runtimeMockModeOverride === false) {
    const def = FEATURE_MAP.get(key);
    if (!def) {
      return "mock";
    }
    const openApiMatches = def.requiredEndpoints.every((req) =>
      hasOpenApiEndpoint(req.method, req.path),
    );
    return def.backendReady && openApiMatches ? "real" : "mock";
  }

  const def = FEATURE_MAP.get(key);
  if (!def) {
    return "mock";
  }

  const envOverride = readFeatureEnvOverride(def.envVar);
  if (envOverride === true) {
    return "mock";
  }
  if (envOverride === false && def.backendReady) {
    return "real";
  }

  const openApiMatches = def.requiredEndpoints.every((req) =>
    hasOpenApiEndpoint(req.method, req.path),
  );
  return def.backendReady && openApiMatches ? "real" : "mock";
}

export function isFeatureMocked(key: FeatureKey): boolean {
  return getFeatureMode(key) === "mock";
}

export function isAnyMockEnabled(): boolean {
  return FEATURE_DEFINITIONS.some((def) => isFeatureMocked(def.key));
}
