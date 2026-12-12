import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { docketPorts } from "@/api";
import type { AdminCreateUserIn, LoginIn, RegisterIn, TokenOut } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";
import { usePendingUndoStore } from "@/lib/pending-undo";

const BOOTSTRAP_STATUS_QUERY_KEY = ["auth", "bootstrap-status"] as const;

function useSessionMutation<TInput>(
  mutationFn: (input: TInput) => Promise<TokenOut>,
  afterSuccess?: (queryClient: ReturnType<typeof useQueryClient>) => void,
) {
  const setSession = useAuthStore((state) => state.setSession);
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn,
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
      afterSuccess?.(queryClient);
      void queryClient.invalidateQueries();
    },
  });
}

export function useBootstrapStatusQuery() {
  return useQuery({
    queryKey: BOOTSTRAP_STATUS_QUERY_KEY,
    queryFn: () => docketPorts.auth.bootstrapStatus(),
    staleTime: 0,
    refetchOnMount: "always",
    retry: false,
  });
}

export function useLoginMutation() {
  return useSessionMutation<LoginIn>((input) => docketPorts.auth.login(input));
}

export function useRegisterEmployeeMutation() {
  return useSessionMutation<RegisterIn>(async (input) => {
    await docketPorts.auth.register(input);
    return docketPorts.auth.login({ email: input.email, password: input.password });
  });
}

export function useBootstrapAdminMutation() {
  return useSessionMutation<RegisterIn>(
    async (input) => {
      await docketPorts.auth.bootstrapAdmin(input);
      return docketPorts.auth.login({ email: input.email, password: input.password });
    },
    (queryClient) => {
      queryClient.setQueryData(BOOTSTRAP_STATUS_QUERY_KEY, {
        adminExists: true,
        bootstrapAvailable: false,
      });
    },
  );
}

export function useAdminCreateUserMutation() {
  return useMutation({
    mutationFn: (input: AdminCreateUserIn) => docketPorts.auth.createUser(input),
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
