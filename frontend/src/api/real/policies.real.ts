import { apiClient, parseErrorResponse, uploadWithProgress } from "@/api/client";
import type { PoliciesPort } from "@/api/ports";
import { mapPolicy, mapPolicyIngestion, mapPolicySearch, mapRule } from "@/api/real/mappers";

export const realPoliciesAdapter: PoliciesPort = {
  async list(params) {
    const { data, response } = await apiClient.GET("/api/v1/policies", {
      params: {
        query: {
          category: params?.category,
          active_only: params?.activeOnly,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapPolicy);
  },

  async get(policyId) {
    const { data, response } = await apiClient.GET("/api/v1/policies/{policy_id}", {
      params: { path: { policy_id: policyId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapPolicy(data);
  },

  async upload(input, onProgress) {
    const formData = new FormData();
    formData.append("title", input.title);
    formData.append("category", input.category);
    formData.append("version", input.version);
    formData.append("effective_date", input.effectiveDate);
    formData.append("file", input.file);
    const raw = await uploadWithProgress<Parameters<typeof mapPolicy>[0]>(
      "/api/v1/policies",
      formData,
      onProgress,
    );
    return mapPolicy(raw);
  },

  async ingest(policyId) {
    const { data, response } = await apiClient.POST("/api/v1/policies/{policy_id}/ingest", {
      params: { path: { policy_id: policyId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapPolicyIngestion(data);
  },

  async deactivate(policyId) {
    const { data, response } = await apiClient.POST("/api/v1/policies/{policy_id}/deactivate", {
      params: { path: { policy_id: policyId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapPolicy(data);
  },

  async activate(policyId) {
    const { data, response } = await apiClient.POST("/api/v1/policies/{policy_id}/activate", {
      params: { path: { policy_id: policyId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapPolicy(data);
  },

  async remove(policyId) {
    const { data, response } = await apiClient.DELETE("/api/v1/policies/{policy_id}", {
      params: { path: { policy_id: policyId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
  },

  async search(input) {
    const { data, response } = await apiClient.POST("/api/v1/policies/search", {
      body: {
        query: input.query,
        top_k: input.topK,
        category: input.category ?? null,
        version: input.version ?? null,
        effective_on: input.effectiveOn ?? null,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapPolicySearch(data);
  },

  async listRules(params) {
    const { data, response } = await apiClient.GET("/api/v1/rules", {
      params: {
        query: {
          policy_id: params?.policyId,
          category: params?.category,
          as_of_date: params?.asOfDate,
          verified_only: params?.verifiedOnly,
          is_verified: params?.isVerified,
          include_inactive: params?.includeInactive,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapRule);
  },

  async createRule(input) {
    const { data, response } = await apiClient.POST("/api/v1/rules", {
      body: {
        policy_id: input.policyId ?? null,
        rule_code: input.ruleCode,
        name: input.name,
        category: input.category,
        max_amount: input.maxAmount ?? null,
        currency: input.currency,
        requires_receipt_over: input.requiresReceiptOver ?? null,
        approval_role_required: input.approvalRoleRequired,
        effective_date: input.effectiveDate,
        is_active: input.isActive,
        conditions_json: input.conditionsJson,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapRule(data);
  },

  async updateRule(ruleId, input) {
    const { data, response } = await apiClient.PATCH("/api/v1/rules/{rule_id}", {
      params: { path: { rule_id: ruleId } },
      body: {
        name: input.name ?? null,
        max_amount: input.maxAmount ?? null,
        currency: input.currency ?? null,
        requires_receipt_over: input.requiresReceiptOver ?? null,
        approval_role_required: input.approvalRoleRequired ?? null,
        effective_date: input.effectiveDate ?? null,
        is_active: input.isActive ?? null,
        is_verified: input.isVerified ?? null,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapRule(data);
  },

  async verifyRule(ruleId) {
    const { data, response } = await apiClient.POST("/api/v1/rules/{rule_id}/verify", {
      params: { path: { rule_id: ruleId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapRule(data);
  },

  async deleteRule(ruleId) {
    const { data, response } = await apiClient.DELETE("/api/v1/rules/{rule_id}", {
      params: { path: { rule_id: ruleId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
  },
};
