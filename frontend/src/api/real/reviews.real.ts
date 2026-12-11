import { apiClient, parseErrorResponse } from "@/api/client";
import type { ReviewsPort } from "@/api/ports";
import { mapDecision, mapReviewQueue } from "@/api/real/mappers";
import { BatchApproveOutSchema } from "@/api/schemas";

export const realReviewsAdapter: ReviewsPort = {
  async listQueue(params) {
    const { data, response } = await apiClient.GET("/api/v1/reviews/queue", {
      params: {
        query: {
          status: params?.status,
          limit: params?.limit,
          offset: params?.offset ?? (params?.cursor ? Number(params.cursor) : undefined),
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapReviewQueue(data);
  },

  async submitDecision(claimId, input) {
    const { data, response } = await apiClient.POST("/api/v1/reviews/claims/{claim_id}/decision", {
      params: { path: { claim_id: claimId } },
      body: {
        action: input.action,
        notes: input.notes ?? null,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapDecision(data);
  },

  async listDecisions(claimId) {
    const { data, response } = await apiClient.GET("/api/v1/reviews/claims/{claim_id}/decisions", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapDecision);
  },

  async batchApprove(input) {
    const { data, response } = await apiClient.POST("/api/v1/reviews/batch-approve", {
      body: {
        claimIds: input.claimIds,
        notes: input.notes ?? null,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return BatchApproveOutSchema.parse(data);
  },
};
