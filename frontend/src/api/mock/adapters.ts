import { z } from "zod";
import { apiRequest, parseErrorResponse, resolveApiUrl, uploadWithProgress } from "@/api/client";
import type {
  AuthPort,
  ChatPort,
  ClaimsPort,
  NotificationsPort,
  OpsPort,
  PoliciesPort,
  ReviewsPort,
} from "@/api/ports";
import {
  AskWhyResponseSchema,
  AuditChainVerifySchema,
  AuditEventSchema,
  BatchApproveOutSchema,
  BootstrapStatusOutSchema,
  ChatMessageSchema,
  ClaimDetailSchema,
  ClaimDocumentSchema,
  ClaimListSchema,
  ClaimTraceSchema,
  EvalResultSchema,
  FailureSimulationConfigSchema,
  FindingSchema,
  InsightsSnapshotSchema,
  JobSchema,
  NotificationSchema,
  PolicyDocSchema,
  PolicyIngestionResultSchema,
  PolicySearchOutSchema,
  ReviewDecisionOutSchema,
  ReviewQueueListSchema,
  RuleSchema,
  SystemReadinessSchema,
  TokenOutSchema,
  UserOutSchema,
  WorkerDrainResultSchema,
} from "@/api/schemas";
import { subscribeToClaimStream } from "@/api/sse";
import { useAuthStore } from "@/lib/auth";

function toQueryString(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== "") {
      search.set(key, String(val));
    }
  }
  const str = search.toString();
  return str ? `?${str}` : "";
}

export const mockAuthAdapter: AuthPort = {
  async login(input) {
    const raw = await apiRequest<unknown>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return TokenOutSchema.parse(raw);
  },

  async register(input) {
    const raw = await apiRequest<unknown>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return UserOutSchema.parse(raw);
  },

  async refresh() {
    try {
      const raw = await apiRequest<unknown>("/api/v1/auth/refresh", {
        method: "POST",
      });
      return TokenOutSchema.parse(raw);
    } catch {
      return null;
    }
  },

  async bootstrapStatus() {
    const raw = await apiRequest<unknown>("/api/v1/auth/bootstrap-status");
    return BootstrapStatusOutSchema.parse(raw);
  },

  async bootstrapAdmin(input) {
    const raw = await apiRequest<unknown>("/api/v1/auth/bootstrap-admin", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return UserOutSchema.parse(raw);
  },

  async me() {
    const raw = await apiRequest<unknown>("/api/v1/auth/me");
    return UserOutSchema.parse(raw);
  },

  async createUser(input) {
    const raw = await apiRequest<unknown>("/api/v1/auth/users", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return UserOutSchema.parse(raw);
  },

  async logout() {
    await apiRequest<void>("/api/v1/auth/logout", { method: "POST" });
  },
};

export const mockClaimsAdapter: ClaimsPort = {
  async list(params) {
    const qs = toQueryString({
      status: params?.status,
      category: params?.category,
      limit: params?.limit,
      offset: params?.offset,
    });
    const raw = await apiRequest<unknown>(`/api/v1/claims${qs}`);
    return ClaimListSchema.parse(raw);
  },

  async get(claimId) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}`);
    return ClaimDetailSchema.parse(raw);
  },

  async submit(input) {
    const raw = await apiRequest<unknown>("/api/v1/claims", {
      method: "POST",
      headers: input.idempotencyKey ? { "Idempotency-Key": input.idempotencyKey } : undefined,
      body: JSON.stringify(input),
    });
    return ClaimDetailSchema.parse(raw);
  },

  async uploadDocument(claimId, file, documentType = "invoice", onProgress) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("document_type", documentType);
    const raw = await uploadWithProgress<unknown>(
      `/api/v1/claims/${claimId}/documents`,
      formData,
      onProgress,
    );
    return ClaimDocumentSchema.parse(raw);
  },

  async getDocumentObjectUrl(documentId) {
    const token = useAuthStore.getState().accessToken;
    const response = await fetch(resolveApiUrl(`/api/v1/documents/${documentId}`), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) {
      throw await parseErrorResponse(response);
    }
    const blob = await response.blob();
    return URL.createObjectURL(blob);
  },

  async deleteDocument(claimId, documentId) {
    await apiRequest<unknown>(`/api/v1/claims/${claimId}/documents/${documentId}`, {
      method: "DELETE",
    });
  },

  async process(claimId) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/process`, {
      method: "POST",
    });
    return ClaimDetailSchema.parse(raw);
  },

  async getFindings(claimId) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/findings`);
    return z.array(FindingSchema).parse(raw);
  },

  async getTrace(claimId) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/trace`);
    return ClaimTraceSchema.parse(raw);
  },

  async manualCorrection(claimId, input) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/resume`, {
      method: "POST",
      body: JSON.stringify(input),
    });
    return ClaimDetailSchema.parse(raw);
  },

  async replyClarification(claimId, input) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/clarification-reply`, {
      method: "POST",
      body: JSON.stringify(input),
    });
    return ClaimDetailSchema.parse(raw);
  },

  streamStatus(claimId, handlers) {
    return subscribeToClaimStream({
      claimId,
      onEvent: handlers.onEvent,
      onError: handlers.onError,
      onFallbackPolling: handlers.onFallbackPolling,
    });
  },
};

export const mockReviewsAdapter: ReviewsPort = {
  async listQueue(params) {
    const qs = toQueryString({
      status: params?.status,
      risk: params?.risk,
      search: params?.search,
      cursor: params?.cursor,
      limit: params?.limit,
      offset: params?.offset,
    });
    const raw = await apiRequest<unknown>(`/api/v1/reviews/queue${qs}`);
    return ReviewQueueListSchema.parse(raw);
  },

  async submitDecision(claimId, input) {
    const raw = await apiRequest<unknown>(`/api/v1/reviews/claims/${claimId}/decision`, {
      method: "POST",
      body: JSON.stringify(input),
    });
    return ReviewDecisionOutSchema.parse(raw);
  },

  async listDecisions(claimId) {
    const raw = await apiRequest<unknown>(`/api/v1/reviews/claims/${claimId}/decisions`);
    return z.array(ReviewDecisionOutSchema).parse(raw);
  },

  async batchApprove(input) {
    const raw = await apiRequest<unknown>("/api/v1/reviews/batch-approve", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return BatchApproveOutSchema.parse(raw);
  },
};

export const mockPoliciesAdapter: PoliciesPort = {
  async list(params) {
    const qs = toQueryString({
      category: params?.category,
      active_only: params?.activeOnly,
    });
    const raw = await apiRequest<unknown>(`/api/v1/policies${qs}`);
    return z.array(PolicyDocSchema).parse(raw);
  },

  async get(policyId) {
    const raw = await apiRequest<unknown>(`/api/v1/policies/${policyId}`);
    return PolicyDocSchema.parse(raw);
  },

  async upload(input, onProgress) {
    const formData = new FormData();
    formData.append("title", input.title);
    formData.append("category", input.category);
    formData.append("version", input.version);
    formData.append("effective_date", input.effectiveDate);
    formData.append("file", input.file);
    const raw = await uploadWithProgress<unknown>("/api/v1/policies", formData, onProgress);
    return PolicyDocSchema.parse(raw);
  },

  async ingest(policyId) {
    const raw = await apiRequest<unknown>(`/api/v1/policies/${policyId}/ingest`, {
      method: "POST",
    });
    return PolicyIngestionResultSchema.parse(raw);
  },

  async deactivate(policyId) {
    const raw = await apiRequest<unknown>(`/api/v1/policies/${policyId}/deactivate`, {
      method: "POST",
    });
    return PolicyDocSchema.parse(raw);
  },

  async activate(policyId) {
    const raw = await apiRequest<unknown>(`/api/v1/policies/${policyId}/activate`, {
      method: "POST",
    });
    return PolicyDocSchema.parse(raw);
  },

  async remove(policyId) {
    await apiRequest<unknown>(`/api/v1/policies/${policyId}`, {
      method: "DELETE",
    });
  },

  async search(input) {
    const raw = await apiRequest<unknown>("/api/v1/policies/search", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return PolicySearchOutSchema.parse(raw);
  },

  async listRules(params) {
    const qs = toQueryString({
      policy_id: params?.policyId,
      category: params?.category,
      as_of_date: params?.asOfDate,
      verified_only: params?.verifiedOnly,
      is_verified: params?.isVerified,
      include_inactive: params?.includeInactive,
    });
    const raw = await apiRequest<unknown>(`/api/v1/rules${qs}`);
    return z.array(RuleSchema).parse(raw);
  },

  async createRule(input) {
    const raw = await apiRequest<unknown>("/api/v1/rules", {
      method: "POST",
      body: JSON.stringify(input),
    });
    return RuleSchema.parse(raw);
  },

  async updateRule(ruleId, input) {
    const raw = await apiRequest<unknown>(`/api/v1/rules/${ruleId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
    });
    return RuleSchema.parse(raw);
  },

  async verifyRule(ruleId) {
    const raw = await apiRequest<unknown>(`/api/v1/rules/${ruleId}/verify`, {
      method: "POST",
    });
    return RuleSchema.parse(raw);
  },

  async deleteRule(ruleId) {
    await apiRequest<unknown>(`/api/v1/rules/${ruleId}`, {
      method: "DELETE",
    });
  },
};

export const mockChatAdapter: ChatPort = {
  async listMessages(claimId) {
    const raw = await apiRequest<{ messages: unknown[] }>(`/api/v1/claims/${claimId}/chat`);
    return z.array(ChatMessageSchema).parse(raw.messages);
  },

  async askWhy(claimId, input, options) {
    const raw = await apiRequest<unknown>(`/api/v1/claims/${claimId}/chat`, {
      method: "POST",
      body: JSON.stringify(input),
      signal: options?.signal,
    });
    const parsed = AskWhyResponseSchema.parse(raw);
    if (options?.onDelta) {
      const words = parsed.message.content.split(" ");
      for (let i = 0; i < words.length; i += 4) {
        const piece = words.slice(i, i + 4).join(" ") + (i + 4 < words.length ? " " : "");
        options.onDelta(piece);
      }
    }
    return parsed;
  },
};

export const mockOpsAdapter: OpsPort = {
  async listAuditEvents(params) {
    const qs = toQueryString({
      claim_id: params?.claimId,
      event_type: params?.eventType,
      limit: params?.limit,
      offset: params?.offset,
    });
    const raw = await apiRequest<unknown>(`/api/v1/audit/events${qs}`);
    return z.array(AuditEventSchema).parse(raw);
  },

  async verifyAuditChain() {
    const raw = await apiRequest<unknown>("/api/v1/audit/verify");
    return AuditChainVerifySchema.parse(raw);
  },

  async exportAuditCsv(params) {
    const qs = toQueryString({
      claim_id: params?.claimId,
      event_type: params?.eventType,
    });
    const token = useAuthStore.getState().accessToken;
    const response = await fetch(resolveApiUrl(`/api/v1/audit/export.csv${qs}`), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) {
      throw await parseErrorResponse(response);
    }
    return response.blob();
  },

  async getInsights() {
    const raw = await apiRequest<unknown>("/api/v1/insights");
    return InsightsSnapshotSchema.parse(raw);
  },

  async runEvaluation(datasetName) {
    const raw = await apiRequest<unknown>("/api/v1/insights/evaluations/run", {
      method: "POST",
      body: JSON.stringify({ datasetName }),
    });
    return EvalResultSchema.parse(raw);
  },

  async listJobs() {
    const raw = await apiRequest<{ items: unknown[] }>("/api/v1/ops/jobs");
    return z.array(JobSchema).parse(raw.items);
  },

  async retryJob(jobId) {
    const raw = await apiRequest<unknown>(`/api/v1/ops/jobs/${jobId}/retry`, {
      method: "POST",
    });
    return JobSchema.parse(raw);
  },

  async getFailureSimulation() {
    const raw = await apiRequest<unknown>("/api/v1/ops/failure-simulation");
    return FailureSimulationConfigSchema.parse(raw);
  },

  async setFailureSimulation(config) {
    const raw = await apiRequest<unknown>("/api/v1/ops/failure-simulation", {
      method: "PUT",
      body: JSON.stringify(config),
    });
    return FailureSimulationConfigSchema.parse(raw);
  },

  async drainClaims() {
    const raw = await apiRequest<unknown>("/api/v1/worker/drain", { method: "POST" });
    return WorkerDrainResultSchema.parse(raw);
  },

  async drainPolicies() {
    const raw = await apiRequest<unknown>("/api/v1/worker/drain-policies", { method: "POST" });
    return WorkerDrainResultSchema.parse(raw);
  },

  async getReadiness() {
    const raw = await apiRequest<unknown>("/api/v1/readyz");
    return SystemReadinessSchema.parse(raw);
  },
};

export const mockNotificationsAdapter: NotificationsPort = {
  async list(params) {
    const qs = toQueryString({
      unread_only: params?.unreadOnly,
      limit: params?.limit,
      offset: params?.offset,
    });
    const raw = await apiRequest<unknown>(`/api/v1/notifications${qs}`);
    return z.array(NotificationSchema).parse(raw);
  },

  async markRead(notificationId) {
    const raw = await apiRequest<unknown>(`/api/v1/notifications/${notificationId}/read`, {
      method: "POST",
    });
    return NotificationSchema.parse(raw);
  },
};
