import { useMutation, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";
import type { LoginIn } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";
import { usePendingUndoStore } from "@/lib/pending-undo";

export function useLoginMutation() {
  const setSession = useAuthStore((state) => state.setSession);
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: LoginIn) => docketPorts.auth.login(input),
    onSuccess: (tokenOut) => {
      setSession(
        {
          id: tokenOut.user.id,
          email: tokenOut.user.email,
          fullName: tokenOut.user.fullName,
          role: tokenOut.user.role,
        },
        tokenOut.accessToken,
      );
      void queryClient.invalidateQueries();
    },
  });
}

export function useLogoutMutation() {
  const clearSession = useAuthStore((state) => state.clearSession);
  const clearUndo = usePendingUndoStore((state) => state.clear);
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: () => docketPorts.auth.logout(),
    onSettled: () => {
      clearUndo();
      clearSession();
      queryClient.clear();
    },
  });
}
