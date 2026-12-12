import { z } from "zod";
import { ClaimStatusSchema, DocumentTypeSchema, RiskLevelSchema } from "@/api/schemas/common";

export const BoundingBoxSchema = z.object({
  page: z.number().int().min(1),
  x: z.number().min(0).max(1),
  y: z.number().min(0).max(1),
  width: z.number().min(0).max(1),
  height: z.number().min(0).max(1),
});
export type BoundingBox = z.infer<typeof BoundingBoxSchema>;

export const ExtractedFieldSchema = z.object({
  key: z.string(),
  label: z.string(),
  value: z.string().nullable(),
  confidence: z.number().min(0).max(1),
  bbox: BoundingBoxSchema.nullable(),
  required: z.boolean().default(true),
});
export type ExtractedField = z.infer<typeof ExtractedFieldSchema>;

export const ClaimLineItemSchema = z.object({
  id: z.string(),
  description: z.string(),
  quantity: z.number().positive(),
  unitPrice: z.number().nonnegative(),
  amount: z.number().nonnegative(),
  category: z.string().nullable(),
});
export type ClaimLineItem = z.infer<typeof ClaimLineItemSchema>;

export const ClaimDocumentSchema = z.object({
  id: z.string(),
  claimId: z.string(),
  filename: z.string(),
  contentType: z.string(),
  sizeBytes: z.number().int().nonnegative(),
  sha256Checksum: z.string(),
  storageKey: z.string(),
  documentType: DocumentTypeSchema,
  createdAt: z.string(),
  previewUrl: z.string().optional(),
});
export type ClaimDocument = z.infer<typeof ClaimDocumentSchema>;

export const ClaimSummarySchema = z.object({
  id: z.string(),
  claimNumber: z.string(),
  submitterId: z.string(),
  submitterName: z.string(),
  status: ClaimStatusSchema,
  riskLevel: RiskLevelSchema.nullable(),
  vendorName: z.string().nullable(),
  invoiceNumber: z.string().nullable(),
  invoiceDate: z.string().nullable(),
  currency: z.string().length(3),
  totalAmount: z.number().nonnegative(),
  category: z.string(),
  aiSummary: z.string().nullable(),
  aiConfidence: z.number().min(0).max(1).nullable(),
  recommendedAction: z.enum(["approve", "reject", "request_clarification", "escalate"]).nullable(),
  verdict: z.string().nullable(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type ClaimSummary = z.infer<typeof ClaimSummarySchema>;

export const ClaimDetailSchema = ClaimSummarySchema.extend({
  idempotencyKey: z.string().nullable(),
  subtotal: z.number().nonnegative(),
  taxAmount: z.number().nonnegative(),
  description: z.string().nullable(),
  department: z.string().nullable(),
  fingerprint: z.string().nullable(),
  passedQualityGate: z.boolean(),
  missingFields: z.array(z.string()),
  ocrConfidence: z.number().min(0).max(1).nullable(),
  clarificationQuestion: z.string().nullable(),
  lineItems: z.array(ClaimLineItemSchema),
  documents: z.array(ClaimDocumentSchema),
  extractedFields: z.array(ExtractedFieldSchema),
});
export type ClaimDetail = z.infer<typeof ClaimDetailSchema>;

export const ClaimListSchema = z.object({
  items: z.array(ClaimSummarySchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
  nextCursor: z.string().nullable().optional(),
});
export type ClaimList = z.infer<typeof ClaimListSchema>;

export const ClaimLineItemInSchema = z.object({
  description: z.string().min(1).max(300),
  quantity: z.number().positive().default(1),
  unitPrice: z.number().nonnegative(),
  amount: z.number().nonnegative(),
  category: z.string().max(64).nullable().optional(),
});
export type ClaimLineItemIn = z.infer<typeof ClaimLineItemInSchema>;

export const ClaimCreateInSchema = z.object({
  vendorName: z.string().max(200).optional(),
  invoiceNumber: z.string().max(100).optional(),
  invoiceDate: z.string().optional(),
  currency: z.string().length(3).default("INR"),
  subtotal: z.number().nonnegative().default(0),
  taxAmount: z.number().nonnegative().default(0),
  totalAmount: z.number().nonnegative(),
  category: z.string().min(1, "Category is required.").max(64),
  department: z.string().max(80).optional(),
  description: z.string().max(1000).optional(),
  lineItems: z.array(ClaimLineItemInSchema).optional(),
  enqueueProcessing: z.boolean().default(true),
  idempotencyKey: z.string().optional(),
});
export type ClaimCreateIn = z.infer<typeof ClaimCreateInSchema>;

export const ManualCorrectionInSchema = z.object({
  vendorName: z.string().max(200).optional(),
  invoiceNumber: z.string().max(100).optional(),
  invoiceDate: z.string().optional(),
  currency: z.string().length(3).optional(),
  subtotal: z.number().nonnegative().optional(),
  taxAmount: z.number().nonnegative().optional(),
  totalAmount: z.number().nonnegative().optional(),
  category: z.string().min(1).max(64).optional(),
  notes: z.string().max(2000).optional(),
  requeueProcessing: z.boolean().default(true),
});
export type ManualCorrectionIn = z.infer<typeof ManualCorrectionInSchema>;

export const ClarificationReplyInSchema = z.object({
  message: z.string().min(1, "Enter a reply for the reviewer.").max(2000),
  documentIds: z.array(z.string()).default([]),
});
export type ClarificationReplyIn = z.infer<typeof ClarificationReplyInSchema>;

export const AgentStepStatusSchema = z.enum(["pending", "running", "done", "retrying", "failed"]);
export type AgentStepStatus = z.infer<typeof AgentStepStatusSchema>;

export const ProcessingStatusEventSchema = z.object({
  claimId: z.string(),
  stage: z.enum(["reading", "checking", "deciding", "quality_gate", "done", "error"]),
  agents: z.object({
    validation: AgentStepStatusSchema,
    duplicate: AgentStepStatusSchema,
    policy_rag: AgentStepStatusSchema,
  }),
  retryCount: z.number().int().nonnegative(),
  maxRetries: z.number().int().positive(),
  message: z.string(),
  claimStatus: ClaimStatusSchema.optional(),
  error: z.string().nullable().optional(),
});
export type ProcessingStatusEvent = z.infer<typeof ProcessingStatusEventSchema>;
