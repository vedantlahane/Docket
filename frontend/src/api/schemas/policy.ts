import { z } from "zod";
import { PolicyStatusSchema, UserRoleSchema } from "@/api/schemas/common";

export const PolicyDocSchema = z.object({
  id: z.string(),
  title: z.string(),
  category: z.string(),
  version: z.string(),
  effectiveDate: z.string(),
  isActive: z.boolean(),
  status: PolicyStatusSchema,
  ingestionStage: z.string().optional(),
  ingestionError: z.string().nullable().optional(),
  storageKey: z.string(),
  filename: z.string(),
  sha256Checksum: z.string(),
  uploadedBy: z.string(),
  createdAt: z.string(),
});
export type PolicyDoc = z.infer<typeof PolicyDocSchema>;

export const PolicySearchInSchema = z.object({
  query: z.string().min(2).max(1000),
  topK: z.number().int().min(1).max(50).default(5),
  category: z.string().optional(),
  version: z.string().optional(),
  effectiveOn: z.string().optional(),
});
export type PolicySearchIn = z.infer<typeof PolicySearchInSchema>;

export const PolicySearchHitSchema = z.object({
  chunkId: z.string(),
  policyId: z.string(),
  policyTitle: z.string(),
  version: z.string(),
  category: z.string(),
  effectiveDate: z.string(),
  section: z.string(),
  pageNumber: z.number().int().min(1),
  score: z.number(),
  content: z.string(),
});
export type PolicySearchHit = z.infer<typeof PolicySearchHitSchema>;

export const PolicySearchOutSchema = z.object({
  query: z.string(),
  hits: z.array(PolicySearchHitSchema),
});
export type PolicySearchOut = z.infer<typeof PolicySearchOutSchema>;

export const RuleSchema = z.object({
  id: z.string(),
  policyId: z.string().nullable(),
  ruleCode: z.string(),
  name: z.string(),
  category: z.string(),
  maxAmount: z.number().nonnegative().nullable(),
  currency: z.string().length(3),
  requiresReceiptOver: z.number().nonnegative().nullable(),
  approvalRoleRequired: UserRoleSchema,
  effectiveDate: z.string(),
  isVerified: z.boolean(),
  isActive: z.boolean(),
  conditionsJson: z.record(z.string(), z.unknown()),
  createdAt: z.string(),
});
export type Rule = z.infer<typeof RuleSchema>;

export const RuleCreateInSchema = z.object({
  policyId: z.string().nullable().optional(),
  ruleCode: z.string().min(2).max(64),
  name: z.string().min(2).max(200),
  category: z.string().min(1).max(64),
  maxAmount: z.number().nonnegative().nullable().optional(),
  currency: z.string().length(3).default("INR"),
  requiresReceiptOver: z.number().nonnegative().nullable().optional(),
  approvalRoleRequired: UserRoleSchema.default("reviewer"),
  effectiveDate: z.string(),
  isActive: z.boolean().default(true),
  conditionsJson: z.record(z.string(), z.unknown()).default({}),
});
export type RuleCreateIn = z.infer<typeof RuleCreateInSchema>;

export const RuleUpdateInSchema = z.object({
  name: z.string().min(2).max(200).optional(),
  maxAmount: z.number().nonnegative().nullable().optional(),
  currency: z.string().length(3).optional(),
  requiresReceiptOver: z.number().nonnegative().nullable().optional(),
  approvalRoleRequired: UserRoleSchema.optional(),
  effectiveDate: z.string().optional(),
  isActive: z.boolean().optional(),
  isVerified: z.boolean().optional(),
});
export type RuleUpdateIn = z.infer<typeof RuleUpdateInSchema>;

export const PolicyIngestionResultSchema = z.object({
  policyId: z.string(),
  title: z.string(),
  version: z.string(),
  status: PolicyStatusSchema,
  pagesExtracted: z.number().int().nonnegative(),
  chunksIndexed: z.number().int().nonnegative(),
  extractedRules: z.array(RuleSchema),
});
export type PolicyIngestionResult = z.infer<typeof PolicyIngestionResultSchema>;
