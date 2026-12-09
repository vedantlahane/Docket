import type {
  AgentFindingOut,
  AuditEventOut,
  ClaimCreateIn,
  ClaimDetailOut,
  ClaimDocumentOut,
  ClaimListOut,
  ClaimProcessingResultOut,
  ClaimStatus,
  DocumentType,
  ManualCorrectionIn,
  NotificationOut,
  PolicyIngestionResultOut,
  PolicyOut,
  PolicyRuleCreateIn,
  PolicyRuleOut,
  PolicyRuleUpdateIn,
  PolicySearchOut,
  PolicyWorkerDrainResultOut,
  ReadinessOut,
  ReviewDecisionIn,
  ReviewDecisionOut,
  ReviewQueueListOut,
  TokenOut,
  UserOut,
  UserRole,
  WorkerDrainResultOut,
} from "../types/api";

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") ||
  "/api/v1";

async function request<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {}
): Promise<T> {
  const { token, headers, body, ...rest } = options;
  const mergedHeaders = new Headers(headers);
  if (token) {
    mergedHeaders.set("Authorization", `Bearer ${token}`);
  }
  if (body && !(body instanceof FormData) && !mergedHeaders.has("Content-Type")) {
    mergedHeaders.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: mergedHeaders,
    body,
  });

  if (!resp.ok) {
    let errCode = `http_${resp.status}`;
    let errMsg = resp.statusText || "Request failed";
    let errDetails: unknown = null;
    try {
      const payload = await resp.json();
      if (payload?.error) {
        errCode = payload.error.code || errCode;
        errMsg = payload.error.message || errMsg;
        errDetails = payload.error.details ?? null;
      } else if (payload?.detail) {
        errMsg =
          typeof payload.detail === "string"
            ? payload.detail
            : JSON.stringify(payload.detail);
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(resp.status, errCode, errMsg, errDetails);
  }

  return (await resp.json()) as T;
}

export const docketApi = {
  readiness(): Promise<ReadinessOut> {
    return request<ReadinessOut>("/ready");
  },

  login(email: string, password: string): Promise<TokenOut> {
    return request<TokenOut>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  registerEmployee(email: string, fullName: string, password: string): Promise<UserOut> {
    return request<UserOut>("/auth/register", {
      method: "POST",
      body: JSON.stringify({
        email,
        full_name: fullName,
        password,
        role: "employee",
      }),
    });
  },

  bootstrapAdmin(email: string, fullName: string, password: string): Promise<UserOut> {
    return request<UserOut>("/auth/bootstrap-admin", {
      method: "POST",
      body: JSON.stringify({
        email,
        full_name: fullName,
        password,
        role: "admin",
      }),
    });
  },

  me(token: string): Promise<UserOut> {
    return request<UserOut>("/auth/me", { token });
  },

  adminCreateUser(
    token: string,
    payload: { email: string; full_name: string; password: string; role: UserRole }
  ): Promise<UserOut> {
    return request<UserOut>("/auth/users", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  listClaims(
    token: string,
    params: { status?: ClaimStatus | ""; category?: string; limit?: number } = {}
  ): Promise<ClaimListOut> {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.category) qs.set("category", params.category);
    qs.set("limit", String(params.limit ?? 50));
    return request<ClaimListOut>(`/claims?${qs.toString()}`, { token });
  },

  getClaim(token: string, claimId: string): Promise<ClaimDetailOut> {
    return request<ClaimDetailOut>(`/claims/${claimId}`, { token });
  },

  submitClaim(
    token: string,
    payload: ClaimCreateIn,
    idempotencyKey?: string
  ): Promise<ClaimDetailOut> {
    const headers: Record<string, string> = {};
    if (idempotencyKey?.trim()) {
      headers["Idempotency-Key"] = idempotencyKey.trim();
    }
    return request<ClaimDetailOut>("/claims", {
      method: "POST",
      token,
      headers,
      body: JSON.stringify(payload),
    });
  },

  uploadClaimDocument(
    token: string,
    claimId: string,
    file: File,
    documentType: DocumentType
  ): Promise<ClaimDocumentOut> {
    const form = new FormData();
    form.append("file", file);
    form.append("document_type", documentType);
    return request<ClaimDocumentOut>(`/claims/${claimId}/documents`, {
      method: "POST",
      token,
      body: form,
    });
  },

  async downloadDocumentBlob(token: string, documentId: string): Promise<Blob> {
    const resp = await fetch(`${API_BASE}/documents/${documentId}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!resp.ok) {
      throw new ApiError(resp.status, "download_failed", "Failed to download document.");
    }
    return resp.blob();
  },

  processClaimNow(token: string, claimId: string): Promise<ClaimProcessingResultOut> {
    return request<ClaimProcessingResultOut>(`/claims/${claimId}/process`, {
      method: "POST",
      token,
    });
  },

  getClaimFindings(token: string, claimId: string): Promise<AgentFindingOut[]> {
    return request<AgentFindingOut[]>(`/claims/${claimId}/findings`, { token });
  },

  listClaimDecisions(token: string, claimId: string): Promise<ReviewDecisionOut[]> {
    return request<ReviewDecisionOut[]>(`/reviews/claims/${claimId}/decisions`, { token });
  },

  listReviewQueue(
    token: string,
    statusFilter?: ClaimStatus | ""
  ): Promise<ReviewQueueListOut> {
    const qs = new URLSearchParams({ limit: "50" });
    if (statusFilter) qs.set("status", statusFilter);
    return request<ReviewQueueListOut>(`/reviews/queue?${qs.toString()}`, { token });
  },

  submitReviewDecision(
    token: string,
    claimId: string,
    payload: ReviewDecisionIn
  ): Promise<ReviewDecisionOut> {
    return request<ReviewDecisionOut>(`/reviews/claims/${claimId}/decision`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  submitManualCorrection(
    token: string,
    claimId: string,
    payload: ManualCorrectionIn
  ): Promise<ReviewDecisionOut> {
    return request<ReviewDecisionOut>(`/reviews/claims/${claimId}/manual-correction`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  listPolicies(token: string, activeOnly = false): Promise<PolicyOut[]> {
    return request<PolicyOut[]>(`/policies?active_only=${String(activeOnly)}`, { token });
  },

  uploadPolicy(
    token: string,
    payload: {
      title: string;
      category: string;
      version: string;
      effective_date: string;
      file: File;
    }
  ): Promise<PolicyOut> {
    const form = new FormData();
    form.append("title", payload.title);
    form.append("category", payload.category);
    form.append("version", payload.version);
    form.append("effective_date", payload.effective_date);
    form.append("file", payload.file);
    return request<PolicyOut>("/policies", {
      method: "POST",
      token,
      body: form,
    });
  },

  ingestPolicy(token: string, policyId: string): Promise<PolicyIngestionResultOut> {
    return request<PolicyIngestionResultOut>(`/policies/${policyId}/ingest`, {
      method: "POST",
      token,
    });
  },

  deactivatePolicy(token: string, policyId: string): Promise<PolicyOut> {
    return request<PolicyOut>(`/policies/${policyId}/deactivate`, {
      method: "POST",
      token,
    });
  },

  searchPolicies(
    token: string,
    payload: {
      query: string;
      top_k?: number;
      category?: string | null;
      version?: string | null;
      effective_on?: string | null;
    }
  ): Promise<PolicySearchOut> {
    return request<PolicySearchOut>("/policies/search", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  listRules(
    token: string,
    params: { policy_id?: string; category?: string; is_verified?: boolean | null } = {}
  ): Promise<PolicyRuleOut[]> {
    const qs = new URLSearchParams();
    if (params.policy_id) qs.set("policy_id", params.policy_id);
    if (params.category) qs.set("category", params.category);
    if (params.is_verified !== undefined && params.is_verified !== null) {
      qs.set("is_verified", String(params.is_verified));
    }
    const queryStr = qs.toString();
    return request<PolicyRuleOut[]>(`/rules${queryStr ? `?${queryStr}` : ""}`, { token });
  },

  createRule(token: string, payload: PolicyRuleCreateIn): Promise<PolicyRuleOut> {
    return request<PolicyRuleOut>("/rules", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  updateRule(token: string, ruleId: string, payload: PolicyRuleUpdateIn): Promise<PolicyRuleOut> {
    return request<PolicyRuleOut>(`/rules/${ruleId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    });
  },

  verifyRule(token: string, ruleId: string): Promise<PolicyRuleOut> {
    return request<PolicyRuleOut>(`/rules/${ruleId}/verify`, {
      method: "POST",
      token,
    });
  },

  drainClaimWorker(token: string): Promise<WorkerDrainResultOut> {
    return request<WorkerDrainResultOut>("/worker/drain", { method: "POST", token });
  },

  drainPolicyWorker(token: string): Promise<PolicyWorkerDrainResultOut> {
    return request<PolicyWorkerDrainResultOut>("/worker/drain-policies", {
      method: "POST",
      token,
    });
  },

  listNotifications(token: string, unreadOnly = false): Promise<NotificationOut[]> {
    return request<NotificationOut[]>(`/notifications?unread_only=${String(unreadOnly)}`, {
      token,
    });
  },

  markNotificationRead(token: string, notificationId: string): Promise<NotificationOut> {
    return request<NotificationOut>(`/notifications/${notificationId}/read`, {
      method: "POST",
      token,
    });
  },

  listAuditEvents(
    token: string,
    params: { claim_id?: string; event_type?: string; limit?: number } = {}
  ): Promise<AuditEventOut[]> {
    const qs = new URLSearchParams({ limit: String(params.limit ?? 50) });
    if (params.claim_id) qs.set("claim_id", params.claim_id);
    if (params.event_type) qs.set("event_type", params.event_type);
    return request<AuditEventOut[]>(`/audit/events?${qs.toString()}`, { token });
  },
};
