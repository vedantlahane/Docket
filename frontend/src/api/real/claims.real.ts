import {
  apiClient,
  DocketApiError,
  parseErrorResponse,
  resolveApiUrl,
  uploadWithProgress,
} from "@/api/client";
import type { ClaimsPort } from "@/api/ports";
import { mapClaimDetail, mapClaimList, mapDocument, mapFinding } from "@/api/real/mappers";
import { ClaimDocumentSchema, ClaimTraceSchema } from "@/api/schemas";
import { subscribeToClaimStream } from "@/api/sse";
import { useAuthStore } from "@/lib/auth";

export const realClaimsAdapter: ClaimsPort = {
  async list(params) {
    const { data, response } = await apiClient.GET("/api/v1/claims", {
      params: {
        query: {
          status: params?.status,
          category: params?.category,
          limit: params?.limit,
          offset: params?.offset,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapClaimList(data);
  },

  async get(claimId) {
    const { data, response } = await apiClient.GET("/api/v1/claims/{claim_id}", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapClaimDetail(data);
  },

  async submit(input) {
    const { data, response } = await apiClient.POST("/api/v1/claims", {
      headers: input.idempotencyKey ? { "Idempotency-Key": input.idempotencyKey } : undefined,
      body: {
        vendor_name: input.vendorName ?? null,
        invoice_number: input.invoiceNumber ?? null,
        invoice_date: input.invoiceDate ?? null,
        currency: input.currency,
        subtotal: input.subtotal,
        tax_amount: input.taxAmount,
        total_amount: input.totalAmount,
        category: input.category,
        description: input.description ?? null,
        line_items: [],
        enqueue_processing: input.enqueueProcessing,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapClaimDetail(data);
  },

  async uploadDocument(claimId, file, documentType = "invoice", onProgress) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("document_type", documentType);
    const raw = await uploadWithProgress<Parameters<typeof mapDocument>[0]>(
      `/api/v1/claims/${claimId}/documents`,
      formData,
      onProgress,
    );
    return ClaimDocumentSchema.parse(mapDocument(raw));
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

  async process(claimId) {
    const { data, response } = await apiClient.POST("/api/v1/claims/{claim_id}/process", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return realClaimsAdapter.get(claimId);
  },

  async getFindings(claimId) {
    const { data, response } = await apiClient.GET("/api/v1/claims/{claim_id}/findings", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapFinding);
  },

  async getTrace(claimId) {
    const { data, response } = await apiClient.GET("/api/v1/audit/events", {
      params: {
        query: {
          claim_id: claimId,
          event_type: "workflow.completed",
          limit: 1,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    const latest = data[0];
    if (!latest) {
      throw new DocketApiError("No workflow trace recorded for this claim.", { status: 404 });
    }
    const payload = latest.payload ?? {};
    const rawTrace = Array.isArray(payload.trace) ? payload.trace : [];
    const totalTokensObj = (payload.token_usage ?? {}) as Record<string, number>;
    return ClaimTraceSchema.parse({
      claimId,
      threadId: String(payload.checkpoint_thread_id ?? ""),
      totalDurationMs: Number(payload.duration_ms ?? 0),
      totalTokens: Number(totalTokensObj.total_tokens ?? 0),
      totalCostInr: 0,
      steps: rawTrace.map((node, index) => {
        const entry = node as Record<string, unknown>;
        return {
          id: `${latest.id}-${index}`,
          agent: String(entry.node ?? "step"),
          tool: String(entry.node ?? "langgraph_node"),
          startedAt: latest.created_at,
          durationMs: Number(entry.duration_ms ?? 0),
          tokensIn: 0,
          tokensOut: 0,
          retries: 0,
          error: null,
          model: null,
          usedFallback: false,
        };
      }),
    });
  },

  async manualCorrection(claimId, input) {
    const { data, response } = await apiClient.POST(
      "/api/v1/reviews/claims/{claim_id}/manual-correction",
      {
        params: { path: { claim_id: claimId } },
        body: {
          vendor_name: input.vendorName ?? null,
          invoice_number: input.invoiceNumber ?? null,
          invoice_date: input.invoiceDate ?? null,
          currency: input.currency ?? null,
          subtotal: input.subtotal ?? null,
          tax_amount: input.taxAmount ?? null,
          total_amount: input.totalAmount ?? null,
          category: input.category ?? null,
          notes: input.notes ?? null,
          requeue_processing: input.requeueProcessing,
        },
      },
    );
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return realClaimsAdapter.get(claimId);
  },

  async replyClarification() {
    throw new DocketApiError(
      "Clarification text/file reply endpoint is not implemented on the backend.",
      { status: 501, code: "NOT_IMPLEMENTED" },
    );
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
