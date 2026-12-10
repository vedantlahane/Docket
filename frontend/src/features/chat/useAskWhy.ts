import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";

export function useClaimChatMessagesQuery(claimId: string) {
  return useQuery({
    queryKey: ["claim-chat", claimId],
    queryFn: () => docketPorts.chat.listMessages(claimId),
    enabled: Boolean(claimId),
  });
}

export function useAskWhyMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (question: string) => docketPorts.chat.askWhy(claimId, { question }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["claim-chat", claimId] });
    },
  });
}
