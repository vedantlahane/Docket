import { z } from "zod";
import {
  ClaimStatusSchema,
  FindingSeveritySchema,
  ReviewActionSchema,
  RiskLevelSchema,
} from "@/api/schemas/common";

export const PolicyCitationSchema = z.object({
  policyId: z.string(),
  document: z.string(),
  section: z.string(),
  page: z.number().int().min(1),
  version: z.string(),
  effectiveDate: z.string(),
  excerpt: z.string(),
  citedSpan: z.string().optional(),
  chunkId: z.string().optional(),
  inForceOnClaimDate: z.boolean().optional(),
});
export type PolicyCitation = z.infer<typeof PolicyCitationSchema>;

export const DuplicateFieldDiffSchema = z.object({
  field: z.enum(["vendorName", "invoiceNumber", "invoiceDate", "totalAmount"]),
  label: z.string(),
  currentValue: z.string(),
  matchedValue: z.string(),
  differs: z.boolean(),
});
export type DuplicateFieldDiff = z.infer<typeof DuplicateFieldDiffSchema>;

export const DuplicateMatchSchema = z.object({
  matchedClaimId: z.string(),
  matchedClaimNumber: z.string(),
  matchType: z.enum(["exact", "fuzzy"]),
  similarityScore: z.number().min(0).max(1),
  vendorName: z.string().nullable(),
  invoiceNumber: z.string().nullable(),
  invoiceDate: z.string().nullable(),
  totalAmount: z.number().nonnegative(),
  currency: z.string().length(3),
  differences: z.array(DuplicateFieldDiffSchema),
});
export type DuplicateMatch = z.infer<typeof DuplicateMatchSchema>;

const BaseFindingSchema = z.object({
  id: z.string(),
  claimId: z.string(),
  severity: FindingSeveritySchema,
  ruleCode: z.string().nullable(),
  title: z.string(),
  explanation: z.string(),
  sourceFieldKey: z.string().nullable().optional(),
  createdAt: z.string(),
});

export const ValidationFindingSchema = BaseFindingSchema.extend({
  agentType: z.literal("validation"),
  citations: z.array(PolicyCitationSchema).default([]),
  checks: z.object({
    recalculatedTotal: z.number().nullable().optional(),
    statedTotal: z.number().nullable().optional(),
    currencyValid: z.boolean().default(true),
    dateValid: z.boolean().default(true),
  }),
});

export const DuplicateFindingSchema = BaseFindingSchema.extend({
  agentType: z.literal("duplicate"),
  citations: z.array(PolicyCitationSchema).default([]),
  matches: z.array(DuplicateMatchSchema).default([]),
});

export const PolicyRagFindingSchema = BaseFindingSchema.extend({
  agentType: z.literal("policy_rag"),
  citations: z.array(PolicyCitationSchema),
  ruleName: z.string().nullable().optional(),
});

export const SynthesisFindingSchema = BaseFindingSchema.extend({
  agentType: z.literal("synthesis"),
  citations: z.array(PolicyCitationSchema).default([]),
  hasRuleConflict: z.boolean().default(false),
  recommendedStatus: ClaimStatusSchema.optional(),
  riskLevel: RiskLevelSchema.optional(),
});

export const FindingSchema = z.discriminatedUnion("agentType", [
  ValidationFindingSchema,
  DuplicateFindingSchema,
  PolicyRagFindingSchema,
  SynthesisFindingSchema,
]);
export type Finding = z.infer<typeof FindingSchema>;

export const ReviewDecisionInSchema = z.object({
  action: z.enum(["approve", "reject", "request_clarification", "escalate"]),
  notes: z.string().max(2000).optional(),
});
export type ReviewDecisionIn = z.infer<typeof ReviewDecisionInSchema>;

export const ReviewDecisionOutSchema = z.object({
  id: z.string(),
  claimId: z.string(),
  reviewerId: z.string(),
  reviewerName: z.string().optional(),
  action: ReviewActionSchema,
  previousStatus: ClaimStatusSchema,
  newStatus: ClaimStatusSchema,
  notes: z.string().nullable(),
  correctedFields: z.record(z.string(), z.unknown()).nullable(),
  createdAt: z.string(),
});
export type ReviewDecisionOut = z.infer<typeof ReviewDecisionOutSchema>;

export const BatchApproveInSchema = z.object({
  claimIds: z.array(z.string()).min(1, "Select at least one compliant claim."),
  notes: z.string().max(500).optional(),
});
export type BatchApproveIn = z.infer<typeof BatchApproveInSchema>;

export const BatchApproveOutSchema = z.object({
  approvedIds: z.array(z.string()),
  totalAmount: z.number().nonnegative(),
  currency: z.string().length(3),
  decisions: z.array(ReviewDecisionOutSchema),
});
export type BatchApproveOut = z.infer<typeof BatchApproveOutSchema>;

export const ReviewQueueItemSchema = z.object({
  id: z.string(),
  claimNumber: z.string(),
  submitterId: z.string(),
  submitterName: z.string(),
  status: ClaimStatusSchema,
  riskLevel: RiskLevelSchema.nullable(),
  vendorName: z.string().nullable(),
  totalAmount: z.number().nonnegative(),
  currency: z.string().length(3),
  category: z.string(),
  verdict: z.string(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type ReviewQueueItem = z.infer<typeof ReviewQueueItemSchema>;

export const ReviewQueueListSchema = z.object({
  items: z.array(ReviewQueueItemSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
  nextCursor: z.string().nullable().optional(),
});
export type ReviewQueueList = z.infer<typeof ReviewQueueListSchema>;

export const TraceStepSchema = z.object({
  id: z.string(),
  agent: z.string(),
  tool: z.string(),
  startedAt: z.string(),
  durationMs: z.number().nonnegative(),
  tokensIn: z.number().int().nonnegative(),
  tokensOut: z.number().int().nonnegative(),
  retries: z.number().int().nonnegative(),
  error: z.string().nullable(),
  model: z.string().nullable(),
  usedFallback: z.boolean(),
  injectedFailure: z.boolean().optional(),
  parallelGroup: z.string().nullable().optional(),
  inputPreview: z.string().nullable().optional(),
  outputPreview: z.string().nullable().optional(),
});
export type TraceStep = z.infer<typeof TraceStepSchema>;

export const ClaimTraceSchema = z.object({
  claimId: z.string(),
  threadId: z.string(),
  totalDurationMs: z.number().nonnegative(),
  totalTokens: z.number().int().nonnegative(),
  totalCostInr: z.number().nonnegative(),
  steps: z.array(TraceStepSchema),
});
export type ClaimTrace = z.infer<typeof ClaimTraceSchema>;

export const ChatMessageSchema = z.object({
  id: z.string(),
  claimId: z.string(),
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  citations: z.array(PolicyCitationSchema).default([]),
  createdAt: z.string(),
});
export type ChatMessage = z.infer<typeof ChatMessageSchema>;

export const AskWhyInSchema = z.object({
  question: z.string().min(1, "Enter a question.").max(1000),
});
export type AskWhyIn = z.infer<typeof AskWhyInSchema>;

export const AskWhyResponseSchema = z.object({
  message: ChatMessageSchema,
});
export type AskWhyResponse = z.infer<typeof AskWhyResponseSchema>;
