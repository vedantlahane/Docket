import { parseErrorResponse, resolveApiUrl } from "@/api/client";
import { useAuthStore } from "@/lib/auth";

export interface OrganizationDto {
  id: string;
  slug: string;
  name: string;
  is_active: boolean;
  default_currency: string;
  country_code: string;
  tax_regime: string;
  settings_json: Record<string, unknown>;
  active_config_version: number | null;
  active_config_version_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ExpenseCategoryDto {
  id: string;
  tenant_id: string;
  code: string;
  label: string;
  description: string | null;
  canonical_archetype: string;
  aliases_json: string[];
  display_order: number;
  requires_receipt_default: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface FieldDefinitionDto {
  id: string;
  tenant_id: string;
  category_code: string;
  field_key: string;
  kind: "field" | "declaration" | "attachment";
  label: string;
  description: string | null;
  field_type: string;
  widget_hint: string;
  options_json: Array<{ value: string; label: string }>;
  lookup_source: string | null;
  is_required: boolean;
  visible_when: Record<string, unknown> | null;
  required_when: Record<string, unknown> | null;
  validation_json: Record<string, unknown>;
  extraction_hint: string | null;
  prompt_hint: string | null;
  source_chunk_id: string | null;
  source_rule_code: string | null;
  display_order: number;
  is_active: boolean;
}

export interface MasterDataItemDto {
  id: string;
  tenant_id: string;
  data_type: string;
  code: string;
  label: string;
  attributes_json: Record<string, unknown>;
  is_active: boolean;
}

export interface ApprovalStepDto {
  step_order: number;
  approver_type: "role" | "relation";
  target: string;
  sla_hours?: number | null;
  note?: string | null;
}

export interface ApprovalPolicyDto {
  id: string;
  tenant_id: string;
  code: string;
  name: string;
  priority: number;
  when_predicate: Record<string, unknown> | null;
  steps_json: ApprovalStepDto[];
  is_active: boolean;
}

export interface OrgConfigVersionDto {
  id: string;
  tenant_id: string;
  version: number;
  status: string;
  summary: string | null;
  schema_snapshot_json: Record<string, unknown>;
  published_at: string | null;
  created_at: string;
}

export interface ResolvedFieldDto {
  field_key: string;
  category_code: string;
  kind: string;
  label: string;
  description: string | null;
  field_type: string;
  widget_hint: string;
  options: Array<Record<string, unknown>>;
  lookup_source: string | null;
  required: boolean;
  missing: boolean;
  value: unknown;
  source_rule_code: string | null;
  source_excerpt: string | null;
}

export interface ResolvedRuleDto {
  id: string;
  rule_code: string;
  name: string;
  category: string;
  currency: string;
  max_amount: string | null;
  converted_max_amount: string | null;
  per_unit: string | null;
  priority: number;
  requires_receipt_over: string | null;
  approval_role_required: string;
  required_fields: string[];
  required_doc_types: string[];
  required_declarations: string[];
}

export interface ResolvedContractDto {
  tenant_id: string;
  config_version_id: string | null;
  config_version: number | null;
  category: string;
  category_label: string;
  canonical_archetype: string;
  tax_regime: string;
  as_of_date: string;
  fields: ResolvedFieldDto[];
  declarations: ResolvedFieldDto[];
  required_attachments: ResolvedFieldDto[];
  applicable_rules: ResolvedRuleDto[];
  approval_chain: Array<{
    policy_code: string;
    policy_name: string;
    priority: number;
    steps: ApprovalStepDto[];
  }>;
  missing_required_keys: string[];
  validation_errors: Array<{ field_key: string; code: string; message: string }>;
  ready_to_submit: boolean;
}

async function orgFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = useAuthStore.getState().accessToken;
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && init?.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const response = await fetch(resolveApiUrl(`/org${path}`), { ...init, headers });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return (await response.json()) as T;
}

export const orgConfigApi = {
  getOrg: () => orgFetch<OrganizationDto>(""),
  updateOrg: (body: {
    name?: string;
    default_currency?: string;
    country_code?: string;
    tax_regime?: string;
  }) => orgFetch<OrganizationDto>("", { method: "PATCH", body: JSON.stringify(body) }),

  listCategories: () => orgFetch<ExpenseCategoryDto[]>("/categories?include_inactive=true"),
  createCategory: (body: {
    code: string;
    label: string;
    canonical_archetype: string;
    aliases_json?: string[];
    display_order?: number;
    requires_receipt_default?: boolean;
  }) => orgFetch<ExpenseCategoryDto>("/categories", { method: "POST", body: JSON.stringify(body) }),
  updateCategory: (id: string, body: { is_active?: boolean; label?: string }) =>
    orgFetch<ExpenseCategoryDto>(`/categories/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteCategory: (id: string) =>
    orgFetch<{ deleted: boolean; id: string }>(`/categories/${id}`, { method: "DELETE" }),

  listFields: () => orgFetch<FieldDefinitionDto[]>("/fields?include_inactive=true"),
  createField: (body: {
    category_code: string;
    field_key: string;
    kind: "field" | "declaration" | "attachment";
    label: string;
    description?: string;
    field_type: string;
    widget_hint: string;
    lookup_source?: string;
    options_json?: Array<{ value: string; label: string }>;
    is_required: boolean;
    visible_when?: Record<string, unknown> | null;
    required_when?: Record<string, unknown> | null;
    prompt_hint?: string;
    extraction_hint?: string;
  }) => orgFetch<FieldDefinitionDto>("/fields", { method: "POST", body: JSON.stringify(body) }),
  deleteField: (id: string) =>
    orgFetch<{ deleted: boolean; id: string }>(`/fields/${id}`, { method: "DELETE" }),

  listMasterData: () => orgFetch<MasterDataItemDto[]>("/master-data?include_inactive=true"),
  createMasterData: (body: {
    data_type: string;
    code: string;
    label: string;
    attributes_json?: Record<string, unknown>;
  }) => orgFetch<MasterDataItemDto>("/master-data", { method: "POST", body: JSON.stringify(body) }),
  deleteMasterData: (id: string) =>
    orgFetch<{ deleted: boolean; id: string }>(`/master-data/${id}`, { method: "DELETE" }),

  listApprovalPolicies: () =>
    orgFetch<ApprovalPolicyDto[]>("/approval-policies?include_inactive=true"),
  createApprovalPolicy: (body: {
    code: string;
    name: string;
    priority: number;
    when_predicate?: Record<string, unknown> | null;
    steps_json: ApprovalStepDto[];
  }) =>
    orgFetch<ApprovalPolicyDto>("/approval-policies", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteApprovalPolicy: (id: string) =>
    orgFetch<{ deleted: boolean; id: string }>(`/approval-policies/${id}`, { method: "DELETE" }),

  listVersions: () => orgFetch<OrgConfigVersionDto[]>("/config-versions"),
  publishVersion: (summary?: string) =>
    orgFetch<OrgConfigVersionDto>("/config-versions/publish", {
      method: "POST",
      body: JSON.stringify({ summary: summary || undefined }),
    }),

  resolveContract: (body: {
    category: string;
    currency: string;
    total_amount: string;
    expense_date?: string;
    has_receipt?: boolean;
    attached_doc_types?: string[];
    fields?: Record<string, unknown>;
    declarations?: Record<string, boolean>;
    simulated_employee?: {
      grade?: string;
      department?: string;
      location?: string;
      country_code?: string;
      cost_center_code?: string;
    };
  }) =>
    orgFetch<ResolvedContractDto>("/resolve-contract", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listProposals: (status?: string) =>
    orgFetch<ConfigProposalDto[]>(
      status ? `/proposals?status=${encodeURIComponent(status)}` : "/proposals",
    ),
  getProposal: (id: string) => orgFetch<ConfigProposalDto>(`/proposals/${id}`),
  compileProposal: (body: { policy_id: string; incremental?: boolean; summary?: string }) =>
    orgFetch<ConfigProposalDto>("/proposals/compile", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  reviewProposalItem: (
    proposalId: string,
    itemId: string,
    body: {
      status?: "pending" | "approved" | "rejected";
      proposed_payload_json?: Record<string, unknown>;
      reviewer_note?: string;
      allow_unverified?: boolean;
    },
  ) =>
    orgFetch<ConfigProposalDto>(`/proposals/${proposalId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  bulkDecideProposal: (
    proposalId: string,
    body: {
      action: "approve" | "reject";
      item_ids?: string[];
      only_verified?: boolean;
      reviewer_note?: string;
    },
  ) =>
    orgFetch<ConfigProposalDto>(`/proposals/${proposalId}/bulk-decide`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  publishProposal: (
    proposalId: string,
    body: { publish_org_version?: boolean; summary?: string } = { publish_org_version: true },
  ) =>
    orgFetch<ProposalPublishResultDto>(`/proposals/${proposalId}/publish`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  rejectProposal: (proposalId: string, reason?: string) =>
    orgFetch<ConfigProposalDto>(`/proposals/${proposalId}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason: reason || undefined }),
    }),
  listIndexedPolicies: async (): Promise<TenantPolicySummaryDto[]> => {
    const token = useAuthStore.getState().accessToken;
    const headers = new Headers();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    const response = await fetch(resolveApiUrl("/policies?active_only=true&limit=100"), {
      headers,
    });
    if (!response.ok) {
      throw await parseErrorResponse(response);
    }
    return (await response.json()) as TenantPolicySummaryDto[];
  },
};

export interface TenantPolicySummaryDto {
  id: string;
  title: string;
  category: string;
  version: string;
  status: string;
  effective_date: string;
}

export interface ConfigProposalItemDto {
  id: string;
  proposal_id: string;
  tenant_id: string;
  item_type: "category" | "field" | "declaration" | "attachment" | "rule" | "approval_policy";
  operation: "create" | "update" | "unchanged" | "conflict";
  target_key: string;
  title: string;
  proposed_payload_json: Record<string, unknown>;
  existing_payload_json: Record<string, unknown> | null;
  source_chunk_id: string | null;
  source_section: string | null;
  source_page: number | null;
  source_excerpt: string | null;
  citation_verified: boolean;
  confidence: number;
  status: "pending" | "approved" | "rejected" | "published";
  reviewer_note: string | null;
  published_entity_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConfigProposalDto {
  id: string;
  tenant_id: string;
  policy_id: string;
  policy_title: string | null;
  policy_version: string;
  base_config_version_id: string | null;
  base_config_version: number | null;
  status: "draft" | "partially_published" | "published" | "rejected";
  compiler_engine: string;
  source_chunk_hashes_json: Record<string, string>;
  diff_summary_json: Record<string, number>;
  summary: string | null;
  warnings_json: string[];
  created_by: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  published_config_version_id: string | null;
  created_at: string;
  updated_at: string;
  items: ConfigProposalItemDto[];
}

export interface ProposalPublishResultDto {
  proposal: ConfigProposalDto;
  applied_counts: Record<string, number>;
  published_config_version: number | null;
  published_config_version_id: string | null;
}
