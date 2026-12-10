import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@/styles/tokens.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { RouterProvider } from "@tanstack/react-router";
import { LazyMotion, MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { isAnyMockEnabled } from "@/api/features";
import { createAppRouter } from "@/router";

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

async function bootstrap() {
  if (isAnyMockEnabled()) {
    const { startMockWorker } = await import("@/mocks/browser");
    await startMockWorker();
  }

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
