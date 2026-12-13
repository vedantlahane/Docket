import type { QueryClient } from "@tanstack/react-query";
import { createRootRouteWithContext, Link, Outlet } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { ErrorBoundary, type FallbackProps } from "react-error-boundary";
import { AppShell } from "@/features/shell/AppShell";
import { getHomeRouteForRole, useAuthStore } from "@/lib/auth";
import { usePendingUndoStore } from "@/lib/pending-undo";
import { useUiStore } from "@/lib/ui-store";
import { Empty } from "@/ui/Empty";
import { ErrorState } from "@/ui/ErrorState";
import { TextLink } from "@/ui/TextLink";

const LazyPendingUndoBar = lazy(() =>
  import("@/features/shell/PendingUndoBar").then((mod) => ({ default: mod.PendingUndoBar })),
);

const LazyCommandPalette = lazy(() =>
  import("@/features/shell/CommandPalette").then((mod) => ({ default: mod.CommandPalette })),
);
const LazyShortcutsSheet = lazy(() =>
  import("@/features/shell/ShortcutsSheet").then((mod) => ({ default: mod.ShortcutsSheet })),
);
const LazyToaster = lazy(() => import("@/ui/Sonner").then((mod) => ({ default: mod.Toaster })));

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
  const commandPaletteOpen = useUiStore((state) => state.commandPaletteOpen);
  const shortcutsOpen = useUiStore((state) => state.shortcutsOpen);
  const hasPendingUndo = usePendingUndoStore((state) => Boolean(state.pending));
  const [paletteActivated, setPaletteActivated] = useState(false);
  const [shortcutsActivated, setShortcutsActivated] = useState(false);

  useEffect(() => {
    if (commandPaletteOpen) setPaletteActivated(true);
  }, [commandPaletteOpen]);

  useEffect(() => {
    if (shortcutsOpen) setShortcutsActivated(true);
  }, [shortcutsOpen]);

  return (
    <AppShell>
      <ErrorBoundary FallbackComponent={RouteErrorFallback}>
        <Outlet />
      </ErrorBoundary>
      {hasPendingUndo ? (
        <Suspense fallback={null}>
          <LazyPendingUndoBar />
        </Suspense>
      ) : null}
      {paletteActivated || commandPaletteOpen ? (
        <Suspense fallback={null}>
          <LazyCommandPalette />
        </Suspense>
      ) : null}
      {shortcutsActivated || shortcutsOpen ? (
        <Suspense fallback={null}>
          <LazyShortcutsSheet />
        </Suspense>
      ) : null}
      <Suspense fallback={null}>
        <LazyToaster />
      </Suspense>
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
