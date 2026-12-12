import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { docketPorts } from "@/api";
import type { PolicyUploadInput, RulesListParams } from "@/api/ports";
import type { PolicySearchIn, Rule, RuleCreateIn } from "@/api/schemas";

export function usePoliciesListQuery() {
  return useQuery({
    queryKey: ["policies"],
    queryFn: () => docketPorts.policies.list(),
    refetchInterval: (query) => {
      const hasInFlight = (query.state.data ?? []).some(
        (policy) => policy.status === "uploaded" || policy.status === "ingesting",
      );
      return hasInFlight ? 350 : false;
    },
  });
}

export function usePolicyIngestionPollQuery(policyId: string | null, onSettled: () => void) {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ["policy-status", policyId],
    enabled: Boolean(policyId),
    queryFn: async () => {
      if (!policyId) {
        throw new Error("Policy ID missing.");
      }
      return docketPorts.policies.get(policyId);
    },
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      if (!status || status === "uploaded" || status === "ingesting") {
        return 300;
      }
      return false;
    },
  });

  const status = query.data?.status;
  useEffect(() => {
    if (!policyId || (status !== "indexed" && status !== "failed")) {
      return;
    }
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: ["policies"] }),
      queryClient.invalidateQueries({ queryKey: ["rules"] }),
    ]).then(() => {
      onSettled();
    });
  }, [onSettled, policyId, queryClient, status]);

  return query;
}

export function useRulesListQuery(params: RulesListParams = {}) {
  return useQuery({
    queryKey: ["rules", params],
    queryFn: () => docketPorts.policies.listRules(params),
  });
}

export function useUploadPolicyMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (input: PolicyUploadInput) => {
      const uploaded = await docketPorts.policies.upload(input);
      const ingestion = await docketPorts.policies.ingest(uploaded.id);
      return { uploaded, ingestion };
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["policies"] }),
        queryClient.invalidateQueries({ queryKey: ["rules"] }),
      ]);
    },
  });
}

export function useDeactivatePolicyMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (policyId: string) => docketPorts.policies.deactivate(policyId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
  });
}

export function useRetryPolicyIngestMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (policyId: string) => docketPorts.policies.ingest(policyId),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["policies"] }),
        queryClient.invalidateQueries({ queryKey: ["rules"] }),
      ]);
    },
  });
}

export function usePolicySearchMutation() {
  return useMutation({
    mutationFn: (input: PolicySearchIn) => docketPorts.policies.search(input),
  });
}

export function useCreateRuleMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: RuleCreateIn) => docketPorts.policies.createRule(input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["rules"] });
    },
  });
}

export function useVerifyRuleMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (ruleId: string) => docketPorts.policies.verifyRule(ruleId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["rules"] });
    },
  });
}

export interface SaveRuleVersionPayload {
  previousRule: Rule;
  nextValues: {
    name: string;
    maxAmount: number | null;
    requiresReceiptOver: number | null;
    approvalRoleRequired: Rule["approvalRoleRequired"];
    effectiveDate: string;
  };
}

export function useSaveRuleVersionMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ previousRule, nextValues }: SaveRuleVersionPayload) => {
      await docketPorts.policies.updateRule(previousRule.id, { isActive: false });
      const createPayload: RuleCreateIn = {
        policyId: previousRule.policyId,
        ruleCode: previousRule.ruleCode,
        name: nextValues.name,
        category: previousRule.category,
        maxAmount: nextValues.maxAmount,
        currency: previousRule.currency,
        requiresReceiptOver: nextValues.requiresReceiptOver,
        approvalRoleRequired: nextValues.approvalRoleRequired,
        effectiveDate: nextValues.effectiveDate,
        isActive: true,
        conditionsJson: {
          ...previousRule.conditionsJson,
          supersedes_rule_id: previousRule.id,
        },
      };
      return docketPorts.policies.createRule(createPayload);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["rules"] });
    },
  });
}
