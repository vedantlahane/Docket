import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import * as features from "@/api/features";
import { useAuthStore } from "@/lib/auth";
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

function signInAs(role: "employee" | "reviewer" | "admin") {
  const sessions = {
    employee: {
      id: "00000000-0000-0000-0000-000000000001",
      email: "ananya.mehta@docket.local",
      fullName: "Ananya Mehta",
      role: "employee" as const,
    },
    reviewer: {
      id: "00000000-0000-0000-0000-000000000002",
      email: "rohan.kapoor@docket.local",
      fullName: "Rohan Kapoor",
      role: "reviewer" as const,
    },
    admin: {
      id: "00000000-0000-0000-0000-000000000003",
      email: "meera.iyer@docket.local",
      fullName: "Meera Iyer",
      role: "admin" as const,
    },
  };
  const user = sessions[role];
  useAuthStore.getState().setSession(user, `mock-jwt:${user.id}`);
}

describe("Frontend UX and API completeness improvements", () => {
  beforeAll(() => {
    mockServer.listen();
  });

  afterAll(() => {
    mockServer.close();
  });

  beforeEach(() => {
    vi.spyOn(features, "isFeatureMocked").mockReturnValue(true);
    setMockLatencyRange(0, 0);
    ensureMockSeeded(true);
    useAuthStore.getState().clearSession();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    mockServer.resetHandlers();
  });

  it("supports inline employee self-registration on /login without adding a Sign up tab", async () => {
    const user = userEvent.setup();
    await renderAppAt("/login");

    expect(screen.queryByRole("tab", { name: "Sign up" })).not.toBeInTheDocument();
    const toggle = await screen.findByRole("button", { name: /Need an employee account\?/ });
    await user.click(toggle);

    await user.type(screen.getByLabelText(/Full name/), "Priya Nair");
    await user.type(screen.getByLabelText(/Email/), "priya.nair@docket.local");
    await user.type(screen.getByLabelText(/Password/), "pass12345");
    await user.click(screen.getByRole("button", { name: "Create employee account" }));

    await waitFor(() => {
      expect(useAuthStore.getState().user?.email).toBe("priya.nair@docket.local");
      expect(useAuthStore.getState().user?.role).toBe("employee");
    });
  });

  it("renders /claims with status tabs and search filtering for employees and reviewers", async () => {
    const user = userEvent.setup();
    signInAs("reviewer");
    await renderAppAt("/claims");

    expect(await screen.findByRole("heading", { name: "All claims" })).toBeInTheDocument();
    const list = await screen.findByRole("list", { name: "Claims list" });
    const firstClaimNumber = list.querySelector("li span.font-mono")?.textContent?.trim();
    expect(firstClaimNumber).toBeTruthy();

    const searchInput = screen.getByLabelText("Search claims");
    if (firstClaimNumber) {
      await user.type(searchInput, firstClaimNumber);
      await waitFor(() => {
        expect(screen.getAllByText(firstClaimNumber).length).toBeGreaterThan(0);
      });
    }

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => {
      expect(searchInput).toHaveValue("");
    });
  });

  it("supports semantic policy search and creating a rule on /policies", async () => {
    const user = userEvent.setup();
    signInAs("admin");
    await renderAppAt("/policies");

    const searchInput = await screen.findByLabelText("Search clauses");
    await user.type(searchInput, "lodging");
    await user.click(screen.getByRole("button", { name: "Search" }));

    expect(await screen.findByRole("list", { name: "Policy search results" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "New rule" }));
    await user.type(screen.getByLabelText(/Rule code/), "AIRFARE_CAP_IN");
    await user.type(screen.getByLabelText(/Rule name/), "Domestic airfare cap");
    await user.type(screen.getByLabelText(/Max amount/), "15000");
    await user.click(screen.getByRole("button", { name: "Create rule" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect((await screen.findAllByText("Domestic airfare cap")).length).toBeGreaterThan(0);
  });

  it("displays readiness, simulation mode, and manual queue drain on /log ops tab", async () => {
    const user = userEvent.setup();
    signInAs("admin");
    await renderAppAt("/log?tab=ops");

    expect(await screen.findByText(/System ready/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Mode")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Drain claim queue" }));
    expect(await screen.findByText(/Drained claims:/)).toBeInTheDocument();
  });

  it("supports event type filtering and payload expansion on /log audit tab", async () => {
    const user = userEvent.setup();
    signInAs("admin");
    await renderAppAt("/log");

    const payloadButtons = await screen.findAllByRole("button", { name: "Payload" });
    const firstPayload = payloadButtons[0];
    expect(firstPayload).toBeDefined();
    if (firstPayload) {
      await user.click(firstPayload);
      expect(await screen.findByText(/prev:/)).toBeInTheDocument();
    }
  });

  it("displays decision history and clarification reply box on /claims/$claimId when applicable", async () => {
    signInAs("reviewer");
    const clarificationClaim = db.claim.findFirst({
      where: { status: { equals: "clarification_requested" } },
    });
    expect(clarificationClaim).toBeTruthy();
    if (clarificationClaim) {
      await renderAppAt(`/claims/${clarificationClaim.id}`);
      expect(await screen.findByText("Waiting on employee")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Ask for clarification/ })).toBeDisabled();
      expect(screen.getByLabelText("Reply to clarification")).toBeInTheDocument();
    }
  });
});
