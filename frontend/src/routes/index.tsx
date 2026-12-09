import { createFileRoute, redirect } from "@tanstack/react-router";
import { getHomeRouteForRole, useAuthStore } from "@/lib/auth";

export const Route = createFileRoute("/")({
  beforeLoad: () => {
    const { user } = useAuthStore.getState();
    if (!user) {
      throw redirect({ to: "/login" });
    }
    throw redirect({ to: getHomeRouteForRole(user.role) });
  },
});
