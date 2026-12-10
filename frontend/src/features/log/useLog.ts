import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";
import type { AuditListParams } from "@/api/ports";
import type { FailureSimulationConfig } from "@/api/schemas";

export function useAuditEventsQuery(params: AuditListParams = { limit: 200 }) {
  return useQuery({
    queryKey: ["audit", params],
    queryFn: () => docketPorts.ops.listAuditEvents(params),
  });
}

export function useVerifyAuditChainMutation() {
  return useMutation({
    mutationFn: () => docketPorts.ops.verifyAuditChain(),
  });
}

export function useOpsJobsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["ops-jobs"],
    queryFn: () => docketPorts.ops.listJobs(),
    enabled,
  });
}

export function useRetryJobMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (jobId: string) => docketPorts.ops.retryJob(jobId),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["ops-jobs"] }),
        queryClient.invalidateQueries({ queryKey: ["claims"] }),
        queryClient.invalidateQueries({ queryKey: ["queue"] }),
        queryClient.invalidateQueries({ queryKey: ["insights"] }),
        queryClient.invalidateQueries({ queryKey: ["audit"] }),
      ]);
    },
  });
}

export function useFailureSimulationQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["ops-failure-simulation"],
    queryFn: () => docketPorts.ops.getFailureSimulation(),
    enabled,
  });
}

export function useSetFailureSimulationMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (config: FailureSimulationConfig) => docketPorts.ops.setFailureSimulation(config),
    onSuccess: (updated) => {
      queryClient.setQueryData(["ops-failure-simulation"], updated);
    },
  });
}
