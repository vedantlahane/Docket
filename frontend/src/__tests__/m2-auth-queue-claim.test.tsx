import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import * as features from "@/api/features";
import { useAuthStore } from "@/lib/auth";
import { usePendingUndoStore } from "@/lib/pending-undo";
import { setMockLatencyRange } from "@/mocks/config";
import { db } from "@/mocks/db";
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

  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("Milestone 2: Login, Queue, and Claim flows", () => {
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
    usePendingUndoStore.getState().clear();
    useAuthStore.getState().clearSession();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    mockServer.resetHandlers();
  });

  it("validates login credentials and signs reviewer into Queue", async () => {
    const user = userEvent.setup();
    await renderAppAt("/login");

    await user.type(screen.getByLabelText(/Email/), "rohan.kapoor@docket.local");
    await user.type(screen.getByLabelText(/Password/), "wrongpass");
    await user.click(screen.getByRole("button", { name: /^Sign in$/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password.");
    });

    await user.clear(screen.getByLabelText(/Password/));
    await user.type(screen.getByLabelText(/Password/), "docket123");
    await user.click(screen.getByRole("button", { name: /^Sign in$/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "What's waiting for me?" })).toBeInTheDocument();
    });
    expect(window.localStorage.getItem("token")).toBeNull();
  });

  it("navigates queue with J/K/Enter, opens Claim, enforces reason dialog, and supports 5s undo", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession(
      {
        id: "00000000-0000-0000-0000-000000000002",
        email: "rohan.kapoor@docket.local",
        fullName: "Rohan Kapoor",
        role: "reviewer",
      },
      "mock-jwt:00000000-0000-0000-0000-000000000002",
    );

    await renderAppAt("/queue");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Review queue" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Compliant \(7\)/ })).toBeInTheDocument();
    });

    // Fast-lane compliant group starts collapsed
    const fastLaneToggle = screen.getByRole("button", { name: /Compliant \(7\)/ });
    expect(fastLaneToggle).toHaveAttribute("aria-expanded", "false");
    await user.click(fastLaneToggle);
    expect(screen.getByRole("button", { name: "Approve all 7" })).toBeInTheDocument();

    // Navigate rows with J / K / Enter
    await user.keyboard("j");
    await user.keyboard("k");
    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(screen.getByRole("link", { name: /Evidence/ })).toBeInTheDocument();
    });

    const firstClaimBefore = db.claim.findFirst({
      where: { id: { equals: "30000000-0000-0000-0000-000000000002" } },
    });
    const initialStatus = firstClaimBefore?.status;

    // Press R to reject -> requires reason
    await user.keyboard("r");
    expect(screen.getByRole("heading", { name: "Reject claim" })).toBeInTheDocument();

    const confirmButtons = screen.getAllByRole("button", { name: /^Reject/ });
    const submitReasonBtn = confirmButtons[confirmButtons.length - 1];
    if (submitReasonBtn) {
      await user.click(submitReasonBtn);
    }
    expect(screen.getByText(/Enter a reason/)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Reason/), "Duplicate receipt submitted.");
    if (submitReasonBtn) {
      await user.click(submitReasonBtn);
    }

    await waitFor(() => {
      expect(screen.getByText(/Rejected\./)).toBeInTheDocument();
    });

    // Undo cancels before API mutation fires
    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => {
      expect(screen.queryByText(/Rejected\./)).not.toBeInTheDocument();
    });
    const afterUndo = db.claim.findFirst({
      where: { id: { equals: "30000000-0000-0000-0000-000000000002" } },
    });
    expect(afterUndo?.status).toBe(initialStatus);
  });

  it("hides Sign up and First admin options on /login when an admin already exists", async () => {
    await renderAppAt("/login");

    expect(await screen.findByRole("button", { name: /^Sign in$/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("tab", { name: "First admin" })).not.toBeInTheDocument();
    });
    expect(screen.queryByRole("tab", { name: "Sign up" })).not.toBeInTheDocument();
  });

  it("shows First admin tab when no admin exists and removes it after first admin creation", async () => {
    const user = userEvent.setup();
    db.user.delete({ where: { id: { equals: "00000000-0000-0000-0000-000000000003" } } });

    await renderAppAt("/login");

    const bootstrapTab = await screen.findByRole("tab", { name: "First admin" });
    expect(screen.queryByRole("tab", { name: "Sign up" })).not.toBeInTheDocument();

    await user.click(bootstrapTab);
    await user.type(screen.getByLabelText(/Full name/), "Vikram Sen");
    await user.type(screen.getByLabelText(/Email/), "vikram.sen@docket.local");
    await user.type(screen.getByLabelText(/Password/), "secret123");
    await user.click(screen.getByRole("button", { name: "Create admin account" }));

    await waitFor(() => {
      expect(useAuthStore.getState().user?.role).toBe("admin");
    });
    expect(useAuthStore.getState().user?.email).toBe("vikram.sen@docket.local");

    useAuthStore.getState().clearSession();
    await renderAppAt("/login");
    expect(await screen.findByRole("button", { name: /^Sign in$/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("tab", { name: "First admin" })).not.toBeInTheDocument();
    });
  });
});
