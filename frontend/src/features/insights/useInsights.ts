import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";

export function useInsightsQuery() {
  return useQuery({
    queryKey: ["insights"],
    queryFn: () => docketPorts.ops.getInsights(),
  });
}

export function useRunEvaluationMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (datasetName?: string) => docketPorts.ops.runEvaluation(datasetName),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}
