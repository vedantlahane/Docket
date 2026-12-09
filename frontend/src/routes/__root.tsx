import type { QueryClient } from "@tanstack/react-query";
import { createRootRouteWithContext, Link, Outlet } from "@tanstack/react-router";
import { ErrorBoundary, type FallbackProps } from "react-error-boundary";
import { AppShell } from "@/features/shell/AppShell";
import { CommandPalette } from "@/features/shell/CommandPalette";
import { PendingUndoBar } from "@/features/shell/PendingUndoBar";
import { ShortcutsSheet } from "@/features/shell/ShortcutsSheet";
import { getHomeRouteForRole, useAuthStore } from "@/lib/auth";
import { Empty, ErrorState, TextLink, Toaster } from "@/ui";

export interface RouterContext {
  queryClient: QueryClient;
}

function RouteErrorFallback({ error, resetErrorBoundary }: FallbackProps) {
  const cause = error instanceof Error ? error.message : "An unexpected rendering error occurred.";
  return (
    <div className="pt-8">
      <ErrorState
        message="Something went wrong on this page."
        cause={cause}
        onRetry={resetErrorBoundary}
      />
    </div>
  );
}

function NotFoundPage() {
  const user = useAuthStore((state) => state.user);
  const home = user ? getHomeRouteForRole(user.role) : "/login";

  return (
    <Empty
      message="Page not found."
      detail="Check the address or return to your workspace."
      action={
        <TextLink asChild arrow="left">
          <Link to={home}>Back to Docket</Link>
        </TextLink>
      }
    />
  );
}

function RootLayout() {
  return (
    <AppShell>
      <ErrorBoundary FallbackComponent={RouteErrorFallback}>
        <Outlet />
      </ErrorBoundary>
      <PendingUndoBar />
      <CommandPalette />
      <ShortcutsSheet />
      <Toaster />
    </AppShell>
  );
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
  errorComponent: ({ error, reset }) => (
    <AppShell>
      <ErrorState
        message="Could not load this route."
        cause={error instanceof Error ? error.message : "Unexpected route error."}
        onRetry={reset}
      />
    </AppShell>
  ),
});
