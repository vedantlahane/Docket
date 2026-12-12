import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";

export function useInboxNotificationsQuery() {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: () => docketPorts.notifications.list({ limit: 100 }),
  });
}

export function useMarkNotificationReadMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (notificationId: string) => docketPorts.notifications.markRead(notificationId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

export interface ClarificationReplyPayload {
  claimId: string;
  notificationId: string;
  message: string;
  files: File[];
}

export function useReplyClarificationMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ claimId, notificationId, message, files }: ClarificationReplyPayload) => {
      const documentIds: string[] = [];
      for (const file of files) {
        const uploaded = await docketPorts.claims.uploadDocument(claimId, file, "supporting");
        documentIds.push(uploaded.id);
      }

      const updatedClaim = await docketPorts.claims.replyClarification(claimId, {
        message,
        documentIds,
      });

      await docketPorts.notifications.markRead(notificationId).catch(() => undefined);
      return updatedClaim;
    },
    onSuccess: async (_claim, variables) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["notifications"] }),
        queryClient.invalidateQueries({ queryKey: ["claims"] }),
        queryClient.invalidateQueries({ queryKey: ["claims", "detail", variables.claimId] }),
        queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] }),
        queryClient.invalidateQueries({ queryKey: ["audit"] }),
      ]);
    },
  });
}
