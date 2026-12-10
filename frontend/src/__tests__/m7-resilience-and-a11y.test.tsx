import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import * as features from "@/api/features";
import { OPENAPI_PATHS } from "@/api/generated/openapi-paths";
import openapiSpec from "@/api/openapi.json";
import { useAuthStore } from "@/lib/auth";
import { setMockLatencyRange } from "@/mocks/config";
import { db } from "@/mocks/db";
import { ensureMockSeeded } from "@/mocks/seed";
import { mockServer } from "@/mocks/server";
import { routeTree } from "@/routeTree.gen";

async function renderAppAt(initialPath: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const router = createRouter({
    routeTree,
    context: { queryClient },
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  });
  await router.load();

  const view = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );

  return { ...view, queryClient, router };
}

function signInReviewer() {
  useAuthStore.getState().setSession(
    {
      id: "00000000-0000-0000-0000-000000000002",
      email: "rohan.kapoor@docket.local",
      fullName: "Rohan Kapoor",
      role: "reviewer",
    },
    "mock-jwt:00000000-0000-0000-0000-000000000002",
  );
}

function signInEmployee() {
  useAuthStore.getState().setSession(
    {
      id: "00000000-0000-0000-0000-000000000001",
      email: "ananya.mehta@docket.local",
      fullName: "Ananya Mehta",
      role: "employee",
    },
    "mock-jwt:00000000-0000-0000-0000-000000000001",
  );
}

describe("Milestone 7 resilience, offline banner, stale data fallback, and contract sync", () => {
  beforeAll(() => {
    mockServer.listen({ onUnhandledFrame: "bypass" });
  });

  afterEach(() => {
    mockServer.resetHandlers();
    vi.restoreAllMocks();
    Object.defineProperty(window.navigator, "onLine", {
      configurable: true,
      value: true,
    });
  });

  afterAll(() => {
    mockServer.close();
  });

  beforeEach(() => {
    useAuthStore.getState().clearSession();
    ensureMockSeeded(true);
    setMockLatencyRange(0, 0);
    vi.spyOn(features, "isFeatureMocked").mockReturnValue(true);
    Object.defineProperty(window.navigator, "onLine", {
      configurable: true,
      value: true,
    });
  });

  it("renders a designed 404 state for unknown routes", async () => {
    signInReviewer();
    await renderAppAt("/does-not-exist-anywhere");

    await waitFor(() => {
      expect(screen.getByText("Page not found.")).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: "Back to Docket" })).toBeInTheDocument();
  });

  it("renders forbidden state when an employee visits reviewer or admin routes", async () => {
    signInEmployee();
    await renderAppAt("/insights");

    await waitFor(() => {
      expect(screen.getByText("Access restricted.")).toBeInTheDocument();
    });
    expect(screen.getByText(/Your role \(employee\) cannot open this route/)).toBeInTheDocument();
  });

  it("toggles an accessible offline banner when network connectivity changes", async () => {
    signInReviewer();
    await renderAppAt("/queue");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "What's waiting for me?" })).toBeInTheDocument();
    });

    expect(screen.queryByText(/You are offline/)).not.toBeInTheDocument();

    Object.defineProperty(window.navigator, "onLine", {
      configurable: true,
      value: false,
    });
    fireEvent(window, new Event("offline"));

    await waitFor(() => {
      expect(
        screen.getByText("You are offline. Showing cached data where available."),
      ).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();

    Object.defineProperty(window.navigator, "onLine", {
      configurable: true,
      value: true,
    });
    fireEvent(window, new Event("online"));

    await waitFor(() => {
      expect(screen.queryByText(/You are offline/)).not.toBeInTheDocument();
    });
  });

  it("keeps cached queue rows visible with an inline stale-data alert when refetch fails", async () => {
    signInReviewer();
    const { queryClient } = await renderAppAt("/queue");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Review queue" })).toBeInTheDocument();
    });

    mockServer.use(
      http.get("*/api/v1/reviews/queue", () =>
        HttpResponse.json(
          {
            error: {
              code: "UPSTREAM_UNAVAILABLE",
              message: "Upstream gateway timeout.",
              request_id: "req-stale-queue-503",
            },
          },
          { status: 503 },
        ),
      ),
    );

    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["reviews", "queue"] });
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Showing cached queue data\. Could not refresh latest claims\./),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("req-stale-queue-503")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Review queue" })).toBeInTheDocument();
  });

  it("keeps cached claim details visible with a stale-data alert when background refetch fails", async () => {
    signInReviewer();
    const seededClaim = db.claim.findFirst({
      where: { claimNumber: { equals: "CLM-2026-0004" } },
    });
    expect(seededClaim).toBeTruthy();
    const claimId = seededClaim?.id ?? "";
    const { queryClient } = await renderAppAt(`/claims/${claimId}`);

    await waitFor(() => {
      expect(screen.getByRole("link", { name: /Evidence/ })).toBeInTheDocument();
    });

    mockServer.use(
      http.get("*/api/v1/claims/:claimId", () =>
        HttpResponse.json(
          {
            error: {
              code: "DB_READ_TIMEOUT",
              message: "Replica read timed out.",
              request_id: "req-stale-claim-504",
            },
          },
          { status: 504 },
        ),
      ),
    );

    await act(async () => {
      await queryClient.refetchQueries({
        queryKey: ["claims", "detail", claimId],
      });
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Showing cached claim data\. Could not refresh latest updates\./),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("req-stale-claim-504")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Evidence/ })).toBeInTheDocument();
  });

  it("keeps generated OPENAPI_PATHS synchronized with src/api/openapi.json", () => {
    const allowed = new Set(["get", "post", "put", "patch", "delete"]);
    const rawPaths = openapiSpec.paths as Record<string, Record<string, unknown>>;

    for (const [routePath, pathItem] of Object.entries(rawPaths)) {
      const expectedMethods = Object.keys(pathItem)
        .map((m) => m.toLowerCase())
        .filter((m) => allowed.has(m))
        .sort();
      if (expectedMethods.length > 0) {
        expect(OPENAPI_PATHS[routePath]).toEqual(expectedMethods);
      }
    }
    expect(Object.keys(OPENAPI_PATHS).length).toBeGreaterThan(0);
  });
});
