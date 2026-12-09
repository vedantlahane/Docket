import { z } from "zod";
import type { FeatureKey } from "@/api/features";
import {
  AskWhyInSchema,
  AskWhyResponseSchema,
  AuditChainVerifySchema,
  BatchApproveInSchema,
  BatchApproveOutSchema,
  ChatMessageSchema,
  ClaimDetailSchema,
  ClaimTraceSchema,
  ClarificationReplyInSchema,
  EvalResultSchema,
  FailureSimulationConfigSchema,
  InsightsSnapshotSchema,
  JobSchema,
  ManualCorrectionInSchema,
  ProcessingStatusEventSchema,
} from "@/api/schemas";

export interface BackendGapSpec {
  feature: FeatureKey;
  title: string;
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  requestSchema: z.ZodType | null;
  responseSchema: z.ZodType;
  notes: string;
}

export const BACKEND_GAP_SPECS: readonly BackendGapSpec[] = [
  {
    feature: "sse_stream",
    title: "Live claim processing SSE stream",
    method: "GET",
    path: "/api/v1/claims/{claim_id}/stream",
    requestSchema: null,
    responseSchema: ProcessingStatusEventSchema,
    notes:
      "Emit SSE events as LangGraph advances through reading -> checking (validation, duplicate, policy_rag parallel agents) -> deciding -> quality_gate/done, including retry attempts and errors.",
  },
  {
    feature: "manual_correction_resume",
    title: "Resume LangGraph workflow after quality gate correction",
    method: "POST",
    path: "/api/v1/claims/{claim_id}/resume",
    requestSchema: ManualCorrectionInSchema,
    responseSchema: ClaimDetailSchema,
    notes:
      "Persist corrected fields, update ExtractedField confidence/bbox records, and immediately resume from LangGraph checkpoint rather than requiring a manual drain call.",
  },
  {
    feature: "clarification_roundtrip",
    title: "Employee clarification reply with text and attachments",
    method: "POST",
    path: "/api/v1/claims/{claim_id}/clarification-reply",
    requestSchema: ClarificationReplyInSchema,
    responseSchema: ClaimDetailSchema,
    notes:
      "Allow claim submitter to reply to clarification_requested with explanatory text and optional uploaded document IDs without forcing scalar field edits, then return claim to review queue.",
  },
  {
    feature: "policy_chat",
    title: "Claim-scoped policy Q&A history",
    method: "GET",
    path: "/api/v1/claims/{claim_id}/chat",
    requestSchema: null,
    responseSchema: z.object({ messages: z.array(ChatMessageSchema) }),
    notes: "Return persisted conversation memory for a claim.",
  },
  {
    feature: "policy_chat",
    title: "Ask policy chat ('Why was this flagged?')",
    method: "POST",
    path: "/api/v1/claims/{claim_id}/chat",
    requestSchema: AskWhyInSchema,
    responseSchema: AskWhyResponseSchema,
    notes:
      "Answer reviewer/employee questions grounded in claim findings and FAISS policy chunks with PolicyCitation references (supports SSE streaming or JSON response).",
  },
  {
    feature: "workflow_trace",
    title: "Structured LangGraph execution trace",
    method: "GET",
    path: "/api/v1/claims/{claim_id}/trace",
    requestSchema: null,
    responseSchema: ClaimTraceSchema,
    notes:
      "Expose full per-step timeline including startedAt, tool name, durationMs, tokensIn, tokensOut, retries, error, model, usedFallback, parallelGroup, and sanitized input/output previews.",
  },
  {
    feature: "failed_jobs_retry",
    title: "List worker and DLQ jobs",
    method: "GET",
    path: "/api/v1/ops/jobs",
    requestSchema: null,
    responseSchema: z.object({ items: z.array(JobSchema) }),
    notes:
      "Admin endpoint returning recent worker runs and dead-letter queue entries with latency, tokens, cost, retries, and error message.",
  },
  {
    feature: "failed_jobs_retry",
    title: "Retry failed/DLQ job",
    method: "POST",
    path: "/api/v1/ops/jobs/{job_id}/retry",
    requestSchema: null,
    responseSchema: JobSchema,
    notes: "Re-enqueue a failed DLQ job and reset retry tracking cleanly.",
  },
  {
    feature: "failure_simulation",
    title: "Get or update admin failure simulation switch",
    method: "PUT",
    path: "/api/v1/ops/failure-simulation",
    requestSchema: FailureSimulationConfigSchema,
    responseSchema: FailureSimulationConfigSchema,
    notes:
      "Toggle fault injection on a selected agent (validation, duplicate, policy_rag, synthesis) to demonstrate retries and deterministic fallback LLM behavior.",
  },
  {
    feature: "insights_metrics",
    title: "Audit KPIs, flagged series, and evaluation snapshot",
    method: "GET",
    path: "/api/v1/insights",
    requestSchema: null,
    responseSchema: InsightsSnapshotSchema,
    notes:
      "Return claimsAudited, flaggedRate, duplicatesCaught, humanAgreementRate, flaggedSeries, and latest evaluation precision/recall/routing accuracy/cost.",
  },
  {
    feature: "eval_runner",
    title: "Run evaluation benchmark suite",
    method: "POST",
    path: "/api/v1/insights/evaluations/run",
    requestSchema: z.object({ datasetName: z.string().optional() }),
    responseSchema: EvalResultSchema,
    notes:
      "Trigger an evaluation run over the labeled claim benchmark and report progress/results.",
  },
  {
    feature: "audit_chain_verify",
    title: "Verify append-only audit hash chain",
    method: "GET",
    path: "/api/v1/audit/verify",
    requestSchema: null,
    responseSchema: AuditChainVerifySchema,
    notes:
      "Add hash and prevHash columns to AuditEvent and verify cryptographic SHA-256 chain integrity across all events.",
  },
  {
    feature: "fast_lane_batch",
    title: "Batch approve compliant claims",
    method: "POST",
    path: "/api/v1/reviews/batch-approve",
    requestSchema: BatchApproveInSchema,
    responseSchema: BatchApproveOutSchema,
    notes:
      "Atomically approve multiple compliant claims in a single reviewer action and emit audit events/notifications.",
  },
];
