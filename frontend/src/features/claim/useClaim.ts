import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";
import type { ReviewDecisionIn } from "@/api/schemas";

export function useClaimDetailQuery(claimId: string) {
  return useQuery({
    queryKey: ["claims", "detail", claimId],
    queryFn: () => docketPorts.claims.get(claimId),
  });
}

export function useClaimFindingsQuery(claimId: string) {
  return useQuery({
    queryKey: ["claims", "findings", claimId],
    queryFn: () => docketPorts.claims.getFindings(claimId),
  });
}

export function useClaimDecisionsQuery(claimId: string) {
  return useQuery({
    queryKey: ["reviews", "decisions", claimId],
    queryFn: () => docketPorts.reviews.listDecisions(claimId),
  });
}

export function useReplyClarificationMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (message: string) =>
      docketPorts.claims.replyClarification(claimId, { message, documentIds: [] }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["claims", "detail", claimId], updated);
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

export function useSubmitDecisionMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: ReviewDecisionIn) => docketPorts.reviews.submitDecision(claimId, input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["claims", "detail", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
      void queryClient.invalidateQueries({ queryKey: ["reviews", "decisions", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["ops"] });
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
      void queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}

export function useProcessClaimMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: () => docketPorts.claims.process(claimId),
    onSuccess: (updated) => {
      queryClient.setQueryData(["claims", "detail", claimId], updated);
      void queryClient.invalidateQueries({ queryKey: ["claims", "detail", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["claims", "findings", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
      void queryClient.invalidateQueries({ queryKey: ["ops"] });
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
      void queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}

export function useDeleteClaimDocumentMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (documentId: string) => docketPorts.claims.deleteDocument(claimId, documentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["claims", "detail", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}
