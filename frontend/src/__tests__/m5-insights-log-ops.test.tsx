import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import * as features from "@/api/features";
import { useAuthStore } from "@/lib/auth";
import { setMockLatencyRange } from "@/mocks/config";
import { ensureMockSeeded } from "@/mocks/seed";
import { mockServer } from "@/mocks/server";
import { routeTree } from "@/routeTree.gen";
import { TooltipProvider } from "@/ui";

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

  return {
    router,
    ...render(
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>
          <RouterProvider router={router} />
        </TooltipProvider>
      </QueryClientProvider>,
    ),
  };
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

function signInAdmin() {
  useAuthStore.getState().setSession(
    {
      id: "00000000-0000-0000-0000-000000000003",
      email: "meera.iyer@docket.local",
      fullName: "Meera Iyer",
      role: "admin",
    },
    "mock-jwt:00000000-0000-0000-0000-000000000003",
  );
}

describe("Milestone 5: Insights, Log Audit, and Ops", () => {
  beforeAll(() => {
    mockServer.listen({ onUnhandledFrame: "error" });
  });

  afterAll(() => {
    mockServer.close();
  });

  beforeEach(() => {
    vi.spyOn(features, "isFeatureMocked").mockReturnValue(true);
    setMockLatencyRange(0, 0);
    ensureMockSeeded(true);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    mockServer.resetHandlers();
  });

  it("renders four KPI metrics, D3 SVG line chart, evaluation text, and hides Run evaluation for reviewer", async () => {
    signInReviewer();
    await renderAppAt("/insights");

    await waitFor(() => {
      expect(screen.getByText("claims audited")).toBeInTheDocument();
    });
    expect(screen.getByText("flagged")).toBeInTheDocument();
    expect(screen.getByText("duplicates caught")).toBeInTheDocument();
    expect(screen.getByText("agreement with humans")).toBeInTheDocument();
    expect(
      await screen.findByRole("img", { name: "Flagged claim rate over time" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Duplicate detection: 94% precision, 91% recall/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run evaluation" })).not.toBeInTheDocument();
  });

  it("allows admin to trigger Run evaluation and updates metrics", async () => {
    const user = userEvent.setup();
    signInAdmin();
    await renderAppAt("/insights");

    const runBtn = await screen.findByRole("button", { name: "Run evaluation" });
    await user.click(runBtn);

    await waitFor(() => {
      expect(
        screen.getByText(/Duplicate detection: 95% precision, 92% recall/i),
      ).toBeInTheDocument();
    });
    expect(await screen.findByText(/Completed \(100%\)/)).toBeInTheDocument();
  });

  it("renders virtualized Audit log, verifies hash chain intact and broken states, and exports CSV", async () => {
    const user = userEvent.setup();
    signInReviewer();
    const createUrlSpy = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:audit-csv");
    const revokeSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});

    await renderAppAt("/log");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
    });
    expect(screen.queryByRole("tab", { name: "Ops" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/claim\.created/).length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "Verify chain" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/Chain intact/);
    });

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(createUrlSpy).toHaveBeenCalledTimes(1);
    expect(revokeSpy).toHaveBeenCalledWith("blob:audit-csv");

    mockServer.use(
      http.get("*/api/v1/audit/verify", () =>
        HttpResponse.json({
          intact: false,
          checkedCount: 43,
          brokenEventId: "evt-tampered-12",
          brokenReason: "Previous hash mismatch at evt-tampered-12.",
        }),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Verify chain" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/Broken at evt-tampered-12/);
    });
  });

  it("allows admin in Ops tab to toggle failure simulation and retry failed jobs", async () => {
    const user = userEvent.setup();
    signInAdmin();
    await renderAppAt("/log?tab=ops");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Failed jobs" })).toBeInTheDocument();
    });
    expect(screen.getByText(/Warning: affects live claim processing runs/)).toBeInTheDocument();

    const simSwitch = screen.getByRole("switch", { name: "Simulate failure" });
    expect(simSwitch).toHaveAttribute("aria-checked", "false");
    await user.click(simSwitch);
    await waitFor(() => {
      expect(screen.getByRole("switch", { name: "Simulate failure" })).toHaveAttribute(
        "aria-checked",
        "true",
      );
    });
    expect(screen.getByText("On")).toBeInTheDocument();

    const initialRetryButtons = screen.getAllByRole("button", { name: "Retry" });
    expect(initialRetryButtons.length).toBeGreaterThan(0);
    await user.click(initialRetryButtons[0] as HTMLElement);

    await waitFor(() => {
      const remaining = screen.queryAllByRole("button", { name: "Retry" });
      expect(remaining.length).toBeLessThan(initialRetryButtons.length);
    });
  });
});
