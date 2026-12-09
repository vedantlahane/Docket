import { z } from "zod";

export const UserRoleSchema = z.enum(["employee", "reviewer", "admin"]);
export type UserRole = z.infer<typeof UserRoleSchema>;

export const ClaimStatusSchema = z.enum([
  "submitted",
  "processing",
  "needs_manual_correction",
  "compliant",
  "needs_information",
  "non_compliant",
  "escalated",
  "approved",
  "rejected",
  "clarification_requested",
]);
export type ClaimStatus = z.infer<typeof ClaimStatusSchema>;

export const RiskLevelSchema = z.enum(["low", "medium", "high", "critical"]);
export type RiskLevel = z.infer<typeof RiskLevelSchema>;

export const DocumentTypeSchema = z.enum(["invoice", "reimbursement_form", "supporting"]);
export type DocumentType = z.infer<typeof DocumentTypeSchema>;

export const AgentTypeSchema = z.enum(["validation", "duplicate", "policy_rag", "synthesis"]);
export type AgentType = z.infer<typeof AgentTypeSchema>;

export const FindingSeveritySchema = z.enum(["info", "warning", "violation", "critical"]);
export type FindingSeverity = z.infer<typeof FindingSeveritySchema>;

export const ReviewActionSchema = z.enum([
  "approve",
  "reject",
  "request_clarification",
  "escalate",
  "manual_correction",
]);
export type ReviewAction = z.infer<typeof ReviewActionSchema>;

export const PolicyStatusSchema = z.enum(["uploaded", "ingesting", "indexed", "failed"]);
export type PolicyStatus = z.infer<typeof PolicyStatusSchema>;

export const ActorTypeSchema = z.enum(["user", "worker", "agent", "system"]);
export type ActorType = z.infer<typeof ActorTypeSchema>;

export const ApiErrorPayloadSchema = z.object({
  error: z
    .object({
      code: z.string(),
      message: z.string(),
      details: z.record(z.string(), z.unknown()).optional(),
      request_id: z.string().optional(),
    })
    .optional(),
  detail: z.union([z.string(), z.array(z.record(z.string(), z.unknown()))]).optional(),
});
export type ApiErrorPayload = z.infer<typeof ApiErrorPayloadSchema>;
