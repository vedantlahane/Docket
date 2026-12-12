import { z } from "zod";
import { apiClient, parseErrorResponse, resolveApiUrl } from "@/api/client";
import type { OpsPort } from "@/api/ports";
import { mapAuditEvent } from "@/api/real/mappers";
import {
  AuditChainVerifySchema,
  EvalResultSchema,
  FailureSimulationConfigSchema,
  InsightsSnapshotSchema,
  JobSchema,
  type SystemReadiness,
  SystemReadinessSchema,
  WorkerDrainResultSchema,
} from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";

export const realOpsAdapter: OpsPort = {
  async listAuditEvents(params) {
    const clampedLimit =
      params?.limit !== undefined ? Math.min(Math.max(1, params.limit), 200) : undefined;
    const { data, response } = await apiClient.GET("/api/v1/audit/events", {
      params: {
        query: {
          claim_id: params?.claimId,
          event_type: params?.eventType,
          limit: clampedLimit,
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
    const { data, response } = await apiClient.GET("/api/v1/audit/verify");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return AuditChainVerifySchema.parse(data);
  },

  async exportAuditCsv(params) {
    const search = new URLSearchParams();
    if (params?.claimId) search.set("claim_id", params.claimId);
    if (params?.eventType) search.set("event_type", params.eventType);
    const qs = search.toString();
    const token = useAuthStore.getState().accessToken;
    const response = await fetch(resolveApiUrl(`/api/v1/audit/export.csv${qs ? `?${qs}` : ""}`), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) {
      throw await parseErrorResponse(response);
    }
    return response.blob();
  },

  async getInsights() {
    const { data, response } = await apiClient.GET("/api/v1/insights");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return InsightsSnapshotSchema.parse(data);
  },

  async runEvaluation(datasetName) {
    const { data, response } = await apiClient.POST("/api/v1/insights/evaluations/run", {
      body: datasetName ? { datasetName } : {},
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return EvalResultSchema.parse(data);
  },

  async listJobs() {
    const { data, response } = await apiClient.GET("/api/v1/ops/jobs");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return z.array(JobSchema).parse(data.items);
  },

  async retryJob(jobId) {
    const { data, response } = await apiClient.POST("/api/v1/ops/jobs/{job_id}/retry", {
      params: { path: { job_id: jobId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return JobSchema.parse(data);
  },

  async getFailureSimulation() {
    const { data, response } = await apiClient.GET("/api/v1/ops/failure-simulation");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return FailureSimulationConfigSchema.parse(data);
  },

  async setFailureSimulation(config) {
    const { data, response } = await apiClient.PUT("/api/v1/ops/failure-simulation", {
      body: config,
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return FailureSimulationConfigSchema.parse(data);
  },

  async drainClaims() {
    const { data, response } = await apiClient.POST("/api/v1/worker/drain");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return WorkerDrainResultSchema.parse({
      processedCount: data.processed_count,
      requeuedCount: data.requeued_count,
      dlqCount: data.dlq_count,
      skippedCount: data.skipped_count,
    });
  },

  async drainPolicies() {
    const { data, response } = await apiClient.POST("/api/v1/worker/drain-policies");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return WorkerDrainResultSchema.parse({
      processedCount: data.processed_count,
      requeuedCount: data.requeued_count,
      dlqCount: data.dlq_count,
      skippedCount: data.skipped_count,
    });
  },

  async getReadiness() {
    const { data, response } = await apiClient.GET("/api/v1/readyz");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    const raw = data as Record<string, unknown>;
    return SystemReadinessSchema.parse({
      status: raw.status === "ready" ? "ready" : "degraded",
      checks: (raw.checks as Record<string, boolean>) ?? {},
      faissIndexedVectors:
        typeof raw.faiss_indexed_vectors === "number" ? raw.faiss_indexed_vectors : undefined,
      llm: raw.llm as SystemReadiness["llm"] | undefined,
    });
  },
};
