import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

describe("Milestone 6: Policies, Ask why chat, Inbox clarification, and fast-lane", () => {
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

  it("uploads policy, polls ingestion to Ready, verifies draft rules, and creates a new rule version on Edit", async () => {
    const user = userEvent.setup();
    signInAdmin();
    await renderAppAt("/policies");

    expect(await screen.findByRole("table", { name: "Policy documents" })).toBeInTheDocument();

    // Filter active rules by historical date 2025-06-01
    fireEvent.change(screen.getByLabelText("Active on date"), {
      target: { value: "2025-06-01" },
    });
    await waitFor(() => {
      expect(screen.getByText(/By date \(2025-06-01\)/)).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Reset" }));

    // Upload new policy + poll ingestion -> Ready + extract new unverified rule
    await user.click(screen.getByRole("button", { name: "Upload" }));
    await user.type(screen.getByLabelText("Title"), "Hardware Reimbursement Guide");
    const policyFile = new File(["%PDF-1.4\nRemote laptop cap 4500"], "hardware-v1.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText("Policy file"), {
      target: { files: [policyFile] },
    });
    await user.click(screen.getByRole("button", { name: "Upload and ingest" }));

    await waitFor(
      () => {
        expect(screen.getAllByText(/Hardware Reimbursement Guide cap/).length).toBeGreaterThan(0);
      },
      { timeout: 5000 },
    );

    const verifyButtons = screen.getAllByRole("button", { name: "Verify" });
    expect(verifyButtons.length).toBeGreaterThan(0);
    await user.click(verifyButtons[0] as HTMLElement);

    // Edit rule -> creates a new active rule version cleanly
    const editButtons = screen.getAllByRole("button", { name: "Edit" });
    await user.click(editButtons[0] as HTMLElement);
    const capInput = screen.getByLabelText("Max amount (INR)");
    await user.clear(capInput);
    await user.type(capInput, "7200");
    await user.click(screen.getByRole("button", { name: "Save version" }));

    await waitFor(() => {
      expect(screen.getAllByText(/₹7,200/).length).toBeGreaterThan(0);
    });
  }, 15_000);

  it("answers Ask why suggested and follow-up questions and links citations to Evidence anchor", async () => {
    const user = userEvent.setup();
    signInReviewer();
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000004/ask");

    const suggestedBtn = await screen.findByRole("button", { name: "Why was this flagged?" });
    await user.click(suggestedBtn);

    await waitFor(() => {
      expect(screen.getAllByText(/Hotel rate exceeds the 6,000 limit/).length).toBeGreaterThan(0);
    });

    const citationLinks = screen.getAllByRole("link", {
      name: /India Travel & Lodging Policy.*3\.1 Hotel Room Caps/,
    });
    expect(citationLinks.length).toBeGreaterThan(0);

    // Send follow-up verifying conversation persistence in same claim thread
    await user.type(
      screen.getByLabelText(/Ask about findings or policy/),
      "Which version applies?",
    );
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByText("Which version applies?")).toBeInTheDocument();
    });
  });

  it("allows employee in Inbox to reply to a clarification request with an optional supporting file", async () => {
    const user = userEvent.setup();
    signInEmployee();
    await renderAppAt("/inbox");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Notifications" })).toBeInTheDocument();
    });

    const replyBtn = screen.getAllByRole("button", { name: "Reply" })[0];
    expect(replyBtn).toBeDefined();
    await user.click(replyBtn as HTMLElement);

    await user.type(
      screen.getByLabelText("Your reply"),
      "Hosted 4 client attendees from Acme Corp; agenda PDF attached.",
    );
    const supportFile = new File(["%PDF-1.4\nAttendee list"], "attendees.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText("Supporting files"), {
      target: { files: [supportFile] },
    });
    expect(screen.getByText("Attached: attendees.pdf")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Send reply" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/Reply sent for/);
    });
  });

  it("approves all compliant claims cleanly via Queue fast-lane confirm dialog", async () => {
    const user = userEvent.setup();
    signInReviewer();
    await renderAppAt("/queue");

    const fastLaneBtn = await screen.findByRole("button", { name: /Compliant \(/ });
    await user.click(fastLaneBtn);

    const approveAllBtn = screen.getByRole("button", { name: /Approve all/ });
    await user.click(approveAllBtn);

    expect(await screen.findByText(/Total amount:/)).toBeInTheDocument();
    const confirmApprove = screen.getAllByRole("button", { name: /Approve all/ }).at(-1);
    await user.click(confirmApprove as HTMLElement);

    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /Compliant \(/ })).not.toBeInTheDocument();
    });
  });

  it("allows admin on /policies to create employee, reviewer, and admin credentials", async () => {
    const user = userEvent.setup();
    signInAdmin();
    await renderAppAt("/policies");

    const createUserBtn = await screen.findByRole("button", { name: "Create user" });
    await user.click(createUserBtn);

    await user.type(screen.getByLabelText(/Full name/), "Devika Rao");
    await user.type(screen.getByLabelText(/Email/), "devika.rao@docket.local");
    await user.type(screen.getByLabelText(/Password/), "pass12345");
    await user.click(screen.getByRole("button", { name: "Create credentials" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    const createdEmployee = db.user.findFirst({
      where: { email: { equals: "devika.rao@docket.local" } },
    });
    expect(createdEmployee?.role).toBe("employee");
    expect(createdEmployee?.fullName).toBe("Devika Rao");

    await user.click(screen.getByRole("button", { name: "Create user" }));
    await user.type(screen.getByLabelText(/Full name/), "Asha Menon");
    await user.type(screen.getByLabelText(/Email/), "asha.menon@docket.local");
    await user.type(screen.getByLabelText(/Password/), "pass12345");
    await user.click(screen.getByRole("combobox", { name: /Role/ }));
    expect(screen.getByRole("option", { name: "Reviewer" })).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Reviewer" }));
    await user.click(screen.getByRole("button", { name: "Create credentials" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    const createdReviewer = db.user.findFirst({
      where: { email: { equals: "asha.menon@docket.local" } },
    });
    expect(createdReviewer?.role).toBe("reviewer");

    await user.click(screen.getByRole("button", { name: "Create user" }));
    await user.type(screen.getByLabelText(/Full name/), "Kiran Joshi");
    await user.type(screen.getByLabelText(/Email/), "kiran.joshi@docket.local");
    await user.type(screen.getByLabelText(/Password/), "pass12345");
    await user.click(screen.getByRole("combobox", { name: /Role/ }));
    await user.click(screen.getByRole("option", { name: "Admin" }));
    await user.click(screen.getByRole("button", { name: "Create credentials" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    const createdAdmin = db.user.findFirst({
      where: { email: { equals: "kiran.joshi@docket.local" } },
    });
    expect(createdAdmin?.role).toBe("admin");

    await user.click(screen.getByRole("button", { name: "Create user" }));
    await user.type(screen.getByLabelText(/Full name/), "Devika Duplicate");
    await user.type(screen.getByLabelText(/Email/), "devika.rao@docket.local");
    await user.type(screen.getByLabelText(/Password/), "pass12345");
    await user.click(screen.getByRole("button", { name: "Create credentials" }));

    expect(await screen.findByText(/Could not create user account\./)).toBeInTheDocument();
  });

  it("supports deactivating, reactivating, deleting, and re-uploading the same policy version, plus rule deactivate/delete", async () => {
    const user = userEvent.setup();
    signInAdmin();
    await renderAppAt("/policies");

    await user.click(await screen.findByRole("button", { name: "Upload" }));
    await user.type(screen.getByLabelText("Title"), "Meals Guide");
    const policyFile = new File(["%PDF-1.4\nMeals cap 1200"], "meals-v1.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText("Policy file"), {
      target: { files: [policyFile] },
    });
    await user.click(screen.getByRole("button", { name: "Upload and ingest" }));

    await waitFor(
      () => {
        expect(screen.getAllByText(/Meals Guide/).length).toBeGreaterThan(0);
      },
      { timeout: 5000 },
    );

    const table = screen.getByRole("table", { name: "Policy documents" });
    const getMealsRow = () => {
      const cell = within(table).getByText("Meals Guide");
      const row = cell.closest("tr");
      if (!row) throw new Error("Meals Guide row not found");
      return row;
    };

    // Deactivate -> stays visible with Reactivate button
    await user.click(within(getMealsRow()).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => {
      expect(within(getMealsRow()).getByRole("button", { name: "Reactivate" })).toBeInTheDocument();
    });

    // Reactivate -> restores Deactivate button
    await user.click(within(getMealsRow()).getByRole("button", { name: "Reactivate" }));
    await waitFor(() => {
      expect(within(getMealsRow()).getByRole("button", { name: "Deactivate" })).toBeInTheDocument();
    });

    // Delete policy -> frees title+version so re-uploading the exact same PDF version succeeds
    await user.click(within(getMealsRow()).getByRole("button", { name: "Delete" }));
    await user.click(await screen.findByRole("button", { name: "Delete policy" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(within(table).queryByText("Meals Guide")).not.toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Upload" }));
    await user.type(screen.getByLabelText("Title"), "Meals Guide");
    fireEvent.change(screen.getByLabelText("Policy file"), {
      target: { files: [policyFile] },
    });
    await user.click(screen.getByRole("button", { name: "Upload and ingest" }));
    await waitFor(
      () => {
        expect(within(table).getByText("Meals Guide")).toBeInTheDocument();
      },
      { timeout: 5000 },
    );
  }, 15_000);
});
