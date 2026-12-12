import { z } from "zod";
import { ActorTypeSchema, AgentTypeSchema } from "@/api/schemas/common";

export const AuditEventSchema = z.object({
  id: z.string(),
  claimId: z.string().nullable(),
  claimNumber: z.string().nullable().optional(),
  actorId: z.string().nullable(),
  actorName: z.string().nullable().optional(),
  actorType: ActorTypeSchema,
  eventType: z.string(),
  payload: z.record(z.string(), z.unknown()),
  hash: z.string(),
  prevHash: z.string(),
  createdAt: z.string(),
});
export type AuditEvent = z.infer<typeof AuditEventSchema>;

export const AuditChainVerifySchema = z.object({
  intact: z.boolean(),
  checkedCount: z.number().int().nonnegative(),
  brokenEventId: z.string().nullable(),
  brokenReason: z.string().nullable(),
});
export type AuditChainVerify = z.infer<typeof AuditChainVerifySchema>;

export const FlaggedSeriesPointSchema = z.object({
  date: z.string(),
  flaggedRate: z.number().min(0).max(1),
  totalClaims: z.number().int().nonnegative(),
});
export type FlaggedSeriesPoint = z.infer<typeof FlaggedSeriesPointSchema>;

export const MetricSchema = z.object({
  claimsAudited: z.number().int().nonnegative(),
  flaggedRate: z.number().min(0).max(1),
  duplicatesCaught: z.number().int().nonnegative(),
  humanAgreementRate: z.number().min(0).max(1),
  medianLatencySec: z.number().nonnegative(),
  costPerClaimInr: z.number().nonnegative(),
  flaggedSeries: z.array(FlaggedSeriesPointSchema),
});
export type Metric = z.infer<typeof MetricSchema>;

export const EvalResultSchema = z.object({
  id: z.string(),
  datasetName: z.string(),
  runDate: z.string(),
  duplicatePrecision: z.number().min(0).max(1),
  duplicateRecall: z.number().min(0).max(1),
  routingAccuracy: z.number().min(0).max(1),
  medianLatencySec: z.number().nonnegative(),
  costPerClaimInr: z.number().nonnegative(),
  status: z.enum(["idle", "running", "completed", "failed"]),
  progressPercent: z.number().min(0).max(100),
});
export type EvalResult = z.infer<typeof EvalResultSchema>;

export const InsightsSnapshotSchema = z.object({
  metrics: MetricSchema,
  latestEval: EvalResultSchema,
});
export type InsightsSnapshot = z.infer<typeof InsightsSnapshotSchema>;

export const JobSchema = z.object({
  id: z.string(),
  jobType: z.enum(["claim_processing", "policy_ingestion"]),
  targetId: z.string(),
  targetLabel: z.string(),
  status: z.enum(["queued", "running", "completed", "retrying", "failed"]),
  attempts: z.number().int().nonnegative(),
  maxRetries: z.number().int().positive(),
  error: z.string().nullable(),
  agent: z.string().nullable(),
  latencyMs: z.number().nonnegative(),
  tokens: z.number().int().nonnegative(),
  costInr: z.number().nonnegative(),
  usedFallback: z.boolean(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Job = z.infer<typeof JobSchema>;

export const FailureSimulationConfigSchema = z.object({
  enabled: z.boolean(),
  agent: AgentTypeSchema,
  mode: z.enum(["transient", "http_500", "timeout"]),
});
export type FailureSimulationConfig = z.infer<typeof FailureSimulationConfigSchema>;

export const NotificationSchema = z.object({
  id: z.string(),
  recipientId: z.string(),
  claimId: z.string().nullable(),
  claimNumber: z.string().nullable().optional(),
  eventType: z.string(),
  message: z.string(),
  question: z.string().nullable().optional(),
  isRead: z.boolean(),
  createdAt: z.string(),
});
export type Notification = z.infer<typeof NotificationSchema>;

export const WorkerDrainResultSchema = z.object({
  processedCount: z.number().int().nonnegative(),
  requeuedCount: z.number().int().nonnegative(),
  dlqCount: z.number().int().nonnegative(),
  skippedCount: z.number().int().nonnegative(),
});
export type WorkerDrainResult = z.infer<typeof WorkerDrainResultSchema>;

export const SystemReadinessSchema = z.object({
  status: z.enum(["ready", "degraded"]),
  checks: z.record(z.string(), z.boolean()),
  faissIndexedVectors: z.number().int().nonnegative().optional(),
  llm: z
    .object({
      provider: z.string(),
      reachable: z.boolean(),
      cached: z.boolean().optional(),
    })
    .optional(),
});
export type SystemReadiness = z.infer<typeof SystemReadinessSchema>;
