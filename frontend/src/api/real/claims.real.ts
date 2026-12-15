import { apiClient, parseErrorResponse, resolveApiUrl, uploadWithProgress } from "@/api/client";
import type { ClaimsPort } from "@/api/ports";
import { mapClaimDetail, mapClaimList, mapDocument, mapFinding } from "@/api/real/mappers";
import { ClaimDetailSchema, ClaimDocumentSchema, ClaimTraceSchema } from "@/api/schemas";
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
        line_items: (input.lineItems ?? []).map((item) => ({
          description: item.description,
          quantity: item.quantity,
          unit_price: item.unitPrice,
          amount: item.amount,
          category: item.category ?? null,
        })),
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

  async deleteDocument(claimId, documentId) {
    const { data, response } = await apiClient.DELETE(
      "/api/v1/claims/{claim_id}/documents/{document_id}",
      {
        params: { path: { claim_id: claimId, document_id: documentId } },
      },
    );
    if (!data) {
      throw await parseErrorResponse(response);
    }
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
    const { data, response } = await apiClient.GET("/api/v1/claims/{claim_id}/trace", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return ClaimTraceSchema.parse(data);
  },

  async manualCorrection(claimId, input) {
    const { data, response } = await apiClient.POST("/api/v1/claims/{claim_id}/resume", {
      params: { path: { claim_id: claimId } },
      body: {
        vendorName: input.vendorName ?? null,
        invoiceNumber: input.invoiceNumber ?? null,
        invoiceDate: input.invoiceDate ?? null,
        currency: input.currency ?? null,
        subtotal: input.subtotal ?? null,
        taxAmount: input.taxAmount ?? null,
        totalAmount: input.totalAmount ?? null,
        category: input.category ?? null,
        notes: input.notes ?? null,
        requeueProcessing: input.requeueProcessing ?? true,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    if ("claimNumber" in (data as Record<string, unknown>)) {
      return ClaimDetailSchema.parse(data);
    }
    return mapClaimDetail(data as unknown as Parameters<typeof mapClaimDetail>[0]);
  },

  async replyClarification(claimId, input) {
    const { data, response } = await apiClient.POST(
      "/api/v1/claims/{claim_id}/clarification-reply",
      {
        params: { path: { claim_id: claimId } },
        body: {
          message: input.message,
          documentIds: input.documentIds ?? [],
        },
      },
    );
    if (!data) {
      throw await parseErrorResponse(response);
    }
    if ("claimNumber" in (data as Record<string, unknown>)) {
      return ClaimDetailSchema.parse(data);
    }
    return mapClaimDetail(data as unknown as Parameters<typeof mapClaimDetail>[0]);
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
