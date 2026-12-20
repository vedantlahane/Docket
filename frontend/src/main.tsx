import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@/styles/tokens.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { RouterProvider } from "@tanstack/react-router";
import { LazyMotion, MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { docketPorts } from "@/api";
import { isAnyMockEnabled, isFeatureMocked } from "@/api/features";
import { useAuthStore } from "@/lib/auth";
import { reloadOnceForChunkError } from "@/lib/chunk-reload";
import { initObservability, recordDiagnosticEvent } from "@/lib/observability";
import { createAppRouter } from "@/router";

initObservability();

window.addEventListener("vite:preloadError", (event) => {
  const payload = (event as Event & { payload?: unknown }).payload;
  recordDiagnosticEvent({
    source: "frontend",
    level: "warn",
    event_type: "ui.chunk_load_error",
    message:
      payload instanceof Error
        ? payload.message
        : "Failed to preload a lazy route chunk (likely stale deploy).",
    stack: payload instanceof Error ? payload.stack : undefined,
  });
  if (reloadOnceForChunkError()) {
    event.preventDefault();
  }
});

const loadMotionFeatures = () => import("motion/react").then((mod) => mod.domAnimation);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
    },
  },
});

const router = createAppRouter(queryClient);

async function restoreSession() {
  if (isFeatureMocked("auth") || useAuthStore.getState().user) {
    return;
  }
  try {
    const refreshed = await docketPorts.auth.refresh();
    if (refreshed) {
      useAuthStore.getState().setSession(
        {
          id: refreshed.user.id,
          email: refreshed.user.email,
          fullName: refreshed.user.fullName,
          role: refreshed.user.role,
        },
        refreshed.accessToken,
      );
    }
  } catch {
    // Stay unauthenticated and let route guards redirect to /login.
  }
}

async function bootstrap() {
  if (isAnyMockEnabled()) {
    const { startMockWorker } = await import("@/mocks/browser");
    await startMockWorker();
  }
  await restoreSession();

  const rootElement = document.getElementById("root");
  if (!rootElement) {
    return;
  }

  createRoot(rootElement).render(
    <StrictMode>
      <LazyMotion features={loadMotionFeatures}>
        <MotionConfig reducedMotion="user">
          <QueryClientProvider client={queryClient}>
            <RouterProvider router={router} />
            {import.meta.env.DEV ? <ReactQueryDevtools initialIsOpen={false} /> : null}
          </QueryClientProvider>
        </MotionConfig>
      </LazyMotion>
    </StrictMode>,
  );

  void import("@/lib/vitals").then((mod) => mod.initWebVitals());
}

void bootstrap();
