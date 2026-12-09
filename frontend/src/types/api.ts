export type UserRole = "employee" | "reviewer" | "admin";

export type ClaimStatus =
  | "submitted"
  | "processing"
  | "needs_manual_correction"
  | "compliant"
  | "needs_information"
  | "non_compliant"
  | "escalated"
  | "approved"
  | "rejected"
  | "clarification_requested";

export type RiskLevel = "low" | "medium" | "high" | "critical";
export type DocumentType = "invoice" | "reimbursement_form" | "supporting";
export type AgentType = "validation" | "duplicate" | "policy_rag" | "synthesis";
export type FindingSeverity = "info" | "warning" | "violation" | "critical";
export type ReviewAction =
  | "approve"
  | "reject"
  | "request_clarification"
  | "escalate"
  | "manual_correction";
export type PolicyStatus = "uploaded" | "ingesting" | "indexed" | "failed";

export interface UserOut {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface TokenOut {
  access_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: UserOut;
}

export interface ClaimLineItemIn {
  description: string;
  quantity: string;
  unit_price: string;
  amount: string;
  category?: string | null;
}

export interface ClaimLineItemOut extends ClaimLineItemIn {
  id: string;
}

export interface ClaimCreateIn {
  vendor_name?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  currency: string;
  subtotal: string;
  tax_amount: string;
  total_amount: string;
  category: string;
  description?: string | null;
  line_items: ClaimLineItemIn[];
  enqueue_processing: boolean;
}

export interface ClaimDocumentOut {
  id: string;
  claim_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256_checksum: string;
  storage_key: string;
  document_type: DocumentType;
  created_at: string;
}

export interface ExtractedDataOut {
  id: string;
  claim_id: string;
  document_id: string | null;
  normalized_payload: Record<string, unknown>;
  confidence_score: number;
  missing_fields: string[];
  passed_quality_gate: boolean;
  created_at: string;
}

export interface ClaimSummaryOut {
  id: string;
  claim_number: string;
  submitter_id: string;
  status: ClaimStatus;
  risk_level: RiskLevel | null;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  currency: string;
  total_amount: string;
  category: string;
  created_at: string;
  updated_at: string;
}

export interface ClaimDetailOut extends ClaimSummaryOut {
  idempotency_key: string | null;
  subtotal: string;
  tax_amount: string;
  description: string | null;
  fingerprint: string | null;
  line_items: ClaimLineItemOut[];
  documents: ClaimDocumentOut[];
  extracted_records: ExtractedDataOut[];
}

export interface ClaimListOut {
  items: ClaimSummaryOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface PolicyCitation {
  policy_id?: string;
  policy_title?: string;
  version?: string;
  section?: string;
  page_number?: number;
  chunk_id?: string;
}

export interface AgentFindingOut {
  id: string;
  claim_id: string;
  agent_type: AgentType;
  severity: FindingSeverity;
  rule_code: string | null;
  title: string;
  explanation: string;
  citations: PolicyCitation[];
  structured_output: Record<string, unknown>;
  created_at: string;
}

export interface ReviewDecisionIn {
  action: Exclude<ReviewAction, "manual_correction">;
  notes?: string | null;
}

export interface ManualCorrectionIn {
  vendor_name?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  currency?: string | null;
  subtotal?: string | null;
  tax_amount?: string | null;
  total_amount?: string | null;
  category?: string | null;
  notes?: string | null;
  requeue_processing: boolean;
}

export interface ReviewDecisionOut {
  id: string;
  claim_id: string;
  reviewer_id: string;
  action: ReviewAction;
  previous_status: ClaimStatus;
  new_status: ClaimStatus;
  notes: string | null;
  corrected_fields: Record<string, unknown> | null;
  created_at: string;
}

export interface ReviewQueueListOut {
  items: ClaimSummaryOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface PolicyOut {
  id: string;
  title: string;
  category: string;
  version: string;
  effective_date: string;
  is_active: boolean;
  status: PolicyStatus;
  storage_key: string;
  filename: string;
  sha256_checksum: string;
  uploaded_by: string;
  created_at: string;
}

export interface PolicySearchHitOut {
  chunk_id: string;
  policy_id: string;
  policy_title: string;
  version: string;
  category: string;
  effective_date: string;
  section: string;
  page_number: number;
  score: number;
  content: string;
}

export interface PolicySearchOut {
  query: string;
  hits: PolicySearchHitOut[];
}

export interface PolicyRuleCreateIn {
  policy_id?: string | null;
  rule_code: string;
  name: string;
  category: string;
  max_amount?: string | null;
  currency: string;
  requires_receipt_over?: string | null;
  approval_role_required: UserRole;
  effective_date: string;
  is_active?: boolean;
}

export interface PolicyRuleUpdateIn {
  name?: string;
  max_amount?: string | null;
  requires_receipt_over?: string | null;
  approval_role_required?: UserRole;
  is_active?: boolean;
}

export interface PolicyRuleOut {
  id: string;
  policy_id: string | null;
  rule_code: string;
  name: string;
  category: string;
  max_amount: string | null;
  currency: string;
  requires_receipt_over: string | null;
  approval_role_required: UserRole;
  effective_date: string;
  is_verified: boolean;
  is_active: boolean;
  conditions_json: Record<string, unknown>;
  created_at: string;
}

export interface PolicyIngestionResultOut {
  policy_id: string;
  title: string;
  version: string;
  status: PolicyStatus;
  pages_extracted: number;
  chunks_indexed: number;
  extracted_rules: PolicyRuleOut[];
}

export interface PolicyWorkerDrainResultOut {
  processed_count: number;
  requeued_count: number;
  dlq_count: number;
  skipped_count: number;
  results: PolicyIngestionResultOut[];
}

export interface ClaimProcessingResultOut {
  claim_id: string;
  claim_number: string;
  status: ClaimStatus;
  risk_level: RiskLevel | null;
  passed_quality_gate: boolean;
  findings_count: number;
  duration_ms: number;
  token_usage: Record<string, number>;
  checkpoint_thread_id: string;
  trace: Array<Record<string, unknown>>;
}

export interface WorkerDrainResultOut {
  processed_count: number;
  requeued_count: number;
  dlq_count: number;
  skipped_count: number;
  results: ClaimProcessingResultOut[];
}

export interface NotificationOut {
  id: string;
  recipient_id: string;
  claim_id: string | null;
  event_type: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface AuditEventOut {
  id: string;
  claim_id: string | null;
  actor_id: string | null;
  actor_type: "user" | "worker" | "agent" | "system";
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ReadinessOut {
  status: string;
  checks: {
    database: boolean;
    storage: boolean;
    queue: boolean;
    faiss_vector_store: boolean;
  };
  faiss_indexed_vectors: number;
}
