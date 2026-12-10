import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";
import type { BatchApproveIn, ClaimStatus, RiskLevel } from "@/api/schemas";

export function useQueueInfiniteQuery(filters: { status?: ClaimStatus; risk?: RiskLevel }) {
  return useInfiniteQuery({
    queryKey: ["reviews", "queue", filters],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      docketPorts.reviews.listQueue({
        status: filters.status,
        risk: filters.risk,
        limit: 20,
        offset: pageParam,
      }),
    getNextPageParam: (lastPage) => {
      if (lastPage.nextCursor) {
        const parsed = Number(lastPage.nextCursor);
        return Number.isFinite(parsed) ? parsed : undefined;
      }
      const next = lastPage.offset + lastPage.items.length;
      return next < lastPage.total ? next : undefined;
    },
  });
}

export function useCompliantFastLaneQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["reviews", "queue", "compliant-fast-lane"],
    enabled,
    queryFn: () =>
      docketPorts.reviews.listQueue({
        status: "compliant",
        limit: 100,
        offset: 0,
      }),
  });
}

export function useBatchApproveMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: BatchApproveIn) => docketPorts.reviews.batchApprove(input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["ops"] });
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
      void queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}
