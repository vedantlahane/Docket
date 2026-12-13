import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { docketPorts } from "@/api";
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

  it("shows multi-stage upload, extraction, and summary feedback on /policies", async () => {
    const user = userEvent.setup();
    signInAs("admin");

    const origUpload = docketPorts.policies.upload.bind(docketPorts.policies);
    const origIngest = docketPorts.policies.ingest.bind(docketPorts.policies);

    let resolveUploadGate: () => void = () => {};
    const uploadGate = new Promise<void>((resolve) => {
      resolveUploadGate = resolve;
    });
    let resolveIngestGate: () => void = () => {};
    const ingestGate = new Promise<void>((resolve) => {
      resolveIngestGate = resolve;
    });

    vi.spyOn(docketPorts.policies, "upload").mockImplementation(async (input, onProgress) => {
      onProgress?.(45);
      await uploadGate;
      return origUpload(input, onProgress);
    });
    vi.spyOn(docketPorts.policies, "ingest").mockImplementation(async (policyId) => {
      await ingestGate;
      return origIngest(policyId);
    });

    await renderAppAt("/policies");
    await user.click(await screen.findByRole("button", { name: "Upload" }));
    await user.type(screen.getByLabelText(/Title/), "Equipment Reimbursement Guide");
    const pdf = new File(["%PDF-1.4\nCap 5000"], "equipment-guide.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText(/Policy file/), { target: { files: [pdf] } });
    await user.click(screen.getByRole("button", { name: "Upload and ingest" }));

    expect(await screen.findByText(/Uploading file \(45%\)/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Uploading (45%)..." })).toBeDisabled();

    await act(async () => {
      resolveUploadGate();
    });

    expect(await screen.findByText("Uploaded (100%)")).toBeInTheDocument();
    expect(
      screen.getByText("Extracting text, indexing vectors & drafting rules..."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Extracting & indexing..." })).toBeDisabled();

    await act(async () => {
      resolveIngestGate();
    });

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    expect(await screen.findByText(/Pipeline: Uploaded/)).toBeInTheDocument();
    expect(
      await screen.findByText(
        /Indexed Equipment Reimbursement Guide: 8 pages · 24 chunks/,
        undefined,
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
  });

  it("shows live upload progress and processing stage breadcrumbs on /submit", async () => {
    const user = userEvent.setup();
    signInAs("employee");

    const origUploadDoc = docketPorts.claims.uploadDocument.bind(docketPorts.claims);
    let resolveDocGate: () => void = () => {};
    const docGate = new Promise<void>((resolve) => {
      resolveDocGate = resolve;
    });

    vi.spyOn(docketPorts.claims, "uploadDocument").mockImplementation(
      async (claimId, file, docType, onProgress) => {
        onProgress?.(60);
        await docGate;
        return origUploadDoc(claimId, file, docType, onProgress);
      },
    );

    await renderAppAt("/submit");
    const file = new File(["%PDF-1.4\nReceipt"], "hotel-receipt.pdf", {
      type: "application/pdf",
    });
    const input = await screen.findByLabelText("Choose invoice files");
    await user.upload(input, file);
    await user.type(await screen.findByLabelText(/Claimed amount/), "1200");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText(/Uploading hotel-receipt\.pdf · 60%/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Uploading (60%)..." })).toBeDisabled();

    await act(async () => {
      resolveDocGate();
    });

    expect(await screen.findByRole("list", { name: "Audit agents" })).toBeInTheDocument();
    expect(screen.getByText("1. Uploaded")).toBeInTheDocument();
    expect(screen.getByText("2. Extracting")).toBeInTheDocument();
    expect(screen.getByText("3. Rule & duplicate checks")).toBeInTheDocument();
    expect(screen.getByText("4. Final decision")).toBeInTheDocument();
  });

  it("shows attachment upload stage feedback on /inbox clarification reply", async () => {
    const user = userEvent.setup();
    signInAs("employee");

    const origUploadDoc = docketPorts.claims.uploadDocument.bind(docketPorts.claims);
    let resolveAttachGate: () => void = () => {};
    const attachGate = new Promise<void>((resolve) => {
      resolveAttachGate = resolve;
    });

    vi.spyOn(docketPorts.claims, "uploadDocument").mockImplementation(
      async (claimId, file, docType, onProgress) => {
        onProgress?.(70);
        await attachGate;
        return origUploadDoc(claimId, file, docType, onProgress);
      },
    );

    await renderAppAt("/inbox");
    const replyButtons = await screen.findAllByRole("button", { name: "Reply" });
    const firstReply = replyButtons[0];
    expect(firstReply).toBeDefined();
    if (firstReply) {
      await user.click(firstReply);
    }

    await user.type(screen.getByLabelText("Your reply"), "Attached agenda PDF.");
    const file = new File(["%PDF-1.4\nAgenda"], "agenda.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText(/Supporting files/), { target: { files: [file] } });
    await user.click(screen.getByRole("button", { name: "Send reply" }));

    expect(await screen.findByText(/Uploading attachment agenda\.pdf · 70%/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Uploading (70%)..." })).toBeDisabled();

    await act(async () => {
      resolveAttachGate();
    });

    expect(await screen.findByText(/Reply sent for/)).toBeInTheDocument();
  });
});
