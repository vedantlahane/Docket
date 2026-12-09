import { apiClient, DocketApiError, parseErrorResponse } from "@/api/client";
import type { OpsPort } from "@/api/ports";
import { mapAuditEvent } from "@/api/real/mappers";

export const realOpsAdapter: OpsPort = {
  async listAuditEvents(params) {
    const { data, response } = await apiClient.GET("/api/v1/audit/events", {
      params: {
        query: {
          claim_id: params?.claimId,
          event_type: params?.eventType,
          limit: params?.limit,
          offset: params?.offset,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapAuditEvent);
  },

  async verifyAuditChain() {
    throw new DocketApiError("Audit hash chain verification is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async getInsights() {
    throw new DocketApiError("Insights metrics endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async runEvaluation() {
    throw new DocketApiError("Evaluation runner endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async listJobs() {
    throw new DocketApiError("Worker/DLQ jobs listing is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async retryJob() {
    throw new DocketApiError("Job retry endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async getFailureSimulation() {
    throw new DocketApiError("Failure simulation endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },

  async setFailureSimulation() {
    throw new DocketApiError("Failure simulation endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },
};
