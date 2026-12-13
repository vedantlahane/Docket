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

export interface ReplyUploadStageInfo {
  phase: "uploading" | "uploaded" | "posting";
  filename?: string;
  index?: number;
  total?: number;
  percent?: number;
}

export interface ClarificationReplyPayload {
  claimId: string;
  notificationId: string;
  message: string;
  files: File[];
  onStageChange?: (info: ReplyUploadStageInfo) => void;
}

export function useReplyClarificationMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      claimId,
      notificationId,
      message,
      files,
      onStageChange,
    }: ClarificationReplyPayload) => {
      const documentIds: string[] = [];
      for (let i = 0; i < files.length; i += 1) {
        const file = files[i];
        if (!file) continue;
        onStageChange?.({
          phase: "uploading",
          filename: file.name,
          index: i + 1,
          total: files.length,
          percent: 0,
        });
        const uploaded = await docketPorts.claims.uploadDocument(
          claimId,
          file,
          "supporting",
          (pct) => {
            onStageChange?.({
              phase: "uploading",
              filename: file.name,
              index: i + 1,
              total: files.length,
              percent: pct,
            });
          },
        );
        documentIds.push(uploaded.id);
        onStageChange?.({
          phase: "uploaded",
          filename: file.name,
          index: i + 1,
          total: files.length,
          percent: 100,
        });
      }

      onStageChange?.({ phase: "posting", total: files.length });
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
