import { parseErrorResponse, resolveApiUrl } from "@/api/client";
import type { ResolvedContractDto } from "@/api/orgConfig";
import { useAuthStore } from "@/lib/auth";

export interface DraftDocumentDto {
  id: string;
  draft_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256_checksum: string;
  image_dhash: string | null;
  document_type: string;
  document_status: string | null;
  document_status_evidence: string | null;
  ocr_engine: string | null;
  ocr_confidence: number | null;
  ocr_payload_json: Record<string, unknown>;
  ocr_warnings_json: string[];
  created_at: string;
}

export interface IntakeWidgetDto {
  widget_id: string;
  field_key: string;
  target: "core" | "metadata" | "declaration" | "attachment" | "confirmation";
  label: string;
  description: string | null;
  field_type: string;
  widget_hint: string;
  required: boolean;
  options: Array<{ value?: unknown; label?: unknown; attributes?: Record<string, unknown> }>;
  value: unknown;
  document_type: string | null;
  source_excerpt: string | null;
}

export interface IntakeCitationDto {
  policyId?: string;
  document?: string;
  section?: string;
  page?: number;
  version?: string;
  effectiveDate?: string;
  excerpt?: string;
  chunkId?: string;
  inForceOnClaimDate?: boolean;
}

export interface IntakeMessageDto {
  id: string;
  draft_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  widgets_json: IntakeWidgetDto[];
  citations_json: IntakeCitationDto[];
  extracted_patch_json: Record<string, unknown>;
  created_at: string;
}

export interface DraftDiscrepancyDto {
  field_key: string;
  label: string;
  current_value: unknown;
  current_source: string;
  incoming_value: unknown;
  incoming_source: string;
  document_id?: string | null;
  resolved?: boolean;
}

export interface DraftDuplicateWarningDto {
  matched_claim_id: string;
  matched_claim_number: string;
  match_type: string;
  similarity_score: number;
  vendor_name?: string | null;
  invoice_number?: string | null;
  total_amount?: string | null;
  currency?: string | null;
  cross_employee?: boolean;
}

export interface DraftProvenanceEntry {
  source: string;
  confidence?: number;
  document_id?: string | null;
  updated_at?: string;
}

export interface ClaimDraftSummaryDto {
  id: string;
  tenant_id: string;
  owner_id: string;
  status: string;
  category: string | null;
  currency: string;
  vendor_name: string | null;
  total_amount: string | null;
  invoice_date: string | null;
  submitted_claim_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ClaimDraftDto {
  id: string;
  tenant_id: string;
  owner_id: string;
  status: string;
  category: string | null;
  currency: string;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  subtotal: string | null;
  tax_amount: string | null;
  total_amount: string | null;
  description: string | null;
  department: string | null;
  cost_center_code: string | null;
  vendor_gstin: string | null;
  buyer_gstin: string | null;
  line_items_json: Array<Record<string, unknown>>;
  metadata_json: Record<string, unknown>;
  declarations_json: Record<string, boolean>;
  field_provenance_json: Record<string, DraftProvenanceEntry>;
  discrepancies_json: DraftDiscrepancyDto[];
  duplicate_warnings_json: DraftDuplicateWarningDto[];
  config_version_id: string | null;
  config_version: number | null;
  submitted_claim_id: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  documents: DraftDocumentDto[];
  messages: IntakeMessageDto[];
  contract: ResolvedContractDto | null;
  core_missing_keys: string[];
  unresolved_discrepancy_count: number;
  can_submit: boolean;
}

export interface DraftMessageTurnDto {
  draft: ClaimDraftDto;
  user_message: IntakeMessageDto;
  assistant_message: IntakeMessageDto;
}

export interface DraftSubmitDto {
  draft: ClaimDraftDto;
  claim_id: string;
  claim_number: string;
  claim_status: string;
}

export interface DraftPatchBody {
  category?: string | null;
  currency?: string | null;
  vendor_name?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  subtotal?: string | number | null;
  tax_amount?: string | number | null;
  total_amount?: string | number | null;
  description?: string | null;
  department?: string | null;
  cost_center_code?: string | null;
  vendor_gstin?: string | null;
  buyer_gstin?: string | null;
  metadata_json?: Record<string, unknown>;
  declarations_json?: Record<string, boolean>;
  resolve_discrepancies?: Array<{
    field_key: string;
    resolution: "keep_current" | "accept_incoming";
  }>;
}

async function intakeFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = useAuthStore.getState().accessToken;
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData) && init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const response = await fetch(resolveApiUrl(`/intake${path}`), { ...init, headers });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return (await response.json()) as T;
}

export const intakeApi = {
  createDraft: (body: { category?: string; currency?: string; description?: string } = {}) =>
    intakeFetch<ClaimDraftDto>("/drafts", { method: "POST", body: JSON.stringify(body) }),

  listDrafts: (status = "active") =>
    intakeFetch<ClaimDraftSummaryDto[]>(`/drafts?status=${encodeURIComponent(status)}`),

  getDraft: (draftId: string) => intakeFetch<ClaimDraftDto>(`/drafts/${draftId}`),

  patchDraft: (draftId: string, body: DraftPatchBody) =>
    intakeFetch<ClaimDraftDto>(`/drafts/${draftId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  discardDraft: (draftId: string) =>
    intakeFetch<{ discarded: boolean; id: string }>(`/drafts/${draftId}`, { method: "DELETE" }),

  uploadDocument: (draftId: string, file: File, documentType = "invoice") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("document_type", documentType);
    return intakeFetch<ClaimDraftDto>(`/drafts/${draftId}/documents`, {
      method: "POST",
      body: fd,
    });
  },

  deleteDocument: (draftId: string, docId: string) =>
    intakeFetch<ClaimDraftDto>(`/drafts/${draftId}/documents/${docId}`, { method: "DELETE" }),

  sendMessage: (draftId: string, content: string) =>
    intakeFetch<DraftMessageTurnDto>(`/drafts/${draftId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),

  submitDraft: (
    draftId: string,
    body: { acknowledge_discrepancies?: boolean; enqueue_processing?: boolean } = {},
  ) =>
    intakeFetch<DraftSubmitDto>(`/drafts/${draftId}/submit`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
