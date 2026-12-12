import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";

export function useClaimChatMessagesQuery(claimId: string) {
  return useQuery({
    queryKey: ["claim-chat", claimId],
    queryFn: () => docketPorts.chat.listMessages(claimId),
    enabled: Boolean(claimId),
  });
}

export interface AskWhyVariables {
  question: string;
  onDelta?: (partialText: string) => void;
  signal?: AbortSignal;
}

export function useAskWhyMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: string | AskWhyVariables) => {
      const payload = typeof input === "string" ? { question: input } : input;
      return docketPorts.chat.askWhy(
        claimId,
        { question: payload.question },
        { onDelta: payload.onDelta, signal: payload.signal },
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["claim-chat", claimId] });
    },
  });
}
