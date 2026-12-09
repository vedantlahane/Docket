import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http, sse } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import * as features from "@/api/features";
import { useAuthStore } from "@/lib/auth";
import { usePendingUndoStore } from "@/lib/pending-undo";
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

  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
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

describe("Milestone 3: Submit, Processing Stream, and Fix Fields", () => {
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
    mockServer.resetHandlers();
  });

  it("validates rejected file types and oversized files in Submit dropzone", async () => {
    signInEmployee();
    await renderAppAt("/submit");

    expect(screen.getByRole("heading", { name: "What are you sending?" })).toBeInTheDocument();
    const input = screen.getByLabelText("Choose invoice files") as HTMLInputElement;

    const badTypeFile = new File(["binary"], "malware.exe", { type: "application/x-msdownload" });
    fireEvent.change(input, { target: { files: [badTypeFile] } });

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "malware.exe was rejected. Only PDF, JPG, and PNG files are accepted.",
      );
    });

    const bigFile = new File(["small"], "oversize.pdf", { type: "application/pdf" });
    Object.defineProperty(bigFile, "size", { value: 11 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [bigFile] } });

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("oversize.pdf exceeds the 10 MB limit.");
    });
  });

  it("runs sample batch through quality gate, highlights focused bbox in Fix fields, resumes stream, and flags hotel claim", async () => {
    const user = userEvent.setup();
    signInReviewer();
    await renderAppAt("/submit");

    await user.click(screen.getByRole("button", { name: "Load sample batch" }));
    expect(screen.getByText("3 files selected")).toBeInTheDocument();
    expect(screen.getByText("grand-oberoi-blurry-scan.png")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Send" }));

    // Blurry receipt hits quality gate and navigates to Fix fields
    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "What did we misread?" })).toBeInTheDocument();
      },
      { timeout: 5000 },
    );

    const fieldList = await screen.findByRole(
      "list",
      { name: "Extracted invoice fields" },
      { timeout: 5000 },
    );
    const labels = Array.from(fieldList.querySelectorAll("label")).map((el) => el.textContent);
    expect(labels[0]).toBe("Invoice date");
    expect(labels.indexOf("Invoice number")).toBeLessThan(labels.indexOf("Category"));

    const invoiceDateInput = screen.getByLabelText("Invoice date");
    await user.click(invoiceDateInput);
    expect(screen.getByTestId("bbox-invoice_date")).toBeInTheDocument();
    expect(screen.getByText("Highlighting Invoice date")).toBeInTheDocument();

    await user.clear(invoiceDateInput);
    await user.type(invoiceDateInput, "2026-12-08");
    await user.click(screen.getByRole("button", { name: "Save and re-check" }));

    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "Done. 1 needs you." })).toBeInTheDocument();
      },
      { timeout: 5000 },
    );

    await user.click(screen.getByRole("link", { name: /Review Oberoi Trident Mumbai/ }));
    await waitFor(() => {
      expect(
        screen.getByText(/Hotel rate exceeds the 6,000 limit\. Likely reject\./),
      ).toBeInTheDocument();
    });
  });

  it("shows employee confirmation message after clean upload", async () => {
    const user = userEvent.setup();
    signInEmployee();
    await renderAppAt("/submit");

    const input = screen.getByLabelText("Choose invoice files") as HTMLInputElement;
    const receipt = new File(["%PDF-1.4 clean"], "indigo-receipt.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [receipt] } });

    await waitFor(() => {
      expect(screen.getByText("indigo-receipt.pdf")).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText(/Claimed amount/), "2400");
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(
      () => {
        expect(
          screen.getByRole("heading", {
            name: "Submitted. We'll tell you if anything's needed.",
          }),
        ).toBeInTheDocument();
      },
      { timeout: 5000 },
    );
    expect(screen.getByRole("link", { name: /Open inbox/ })).toBeInTheDocument();
  });

  it("falls back to TanStack Query polling when SSE returns 404", async () => {
    mockServer.use(
      http.get("*/api/v1/claims/:claimId/stream", () => {
        return HttpResponse.json(
          { error: { code: "NOT_FOUND", message: "SSE unavailable" } },
          { status: 404 },
        );
      }),
    );

    const user = userEvent.setup();
    signInReviewer();
    await renderAppAt("/submit");

    const input = screen.getByLabelText("Choose invoice files") as HTMLInputElement;
    const receipt = new File(["%PDF-1.4 clean"], "clean-hotel.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [receipt] } });
    await waitFor(() => {
      expect(screen.getByText("clean-hotel.pdf")).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText(/Claimed amount/), "4200");
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "Done. All clear." })).toBeInTheDocument();
      },
      { timeout: 5000 },
    );
  });

  it("shows Try again recovery when stream emits error and succeeds on retry", async () => {
    let streamAttempts = 0;
    mockServer.use(
      sse("*/api/v1/claims/:claimId/stream", ({ client, params }) => {
        streamAttempts += 1;
        const claimId = String(params.claimId);
        void (async () => {
          if (streamAttempts === 1) {
            client.send({
              data: JSON.stringify({
                claimId,
                stage: "error",
                agents: { validation: "failed", duplicate: "pending", policy_rag: "pending" },
                retryCount: 3,
                maxRetries: 3,
                message: "Processing failed after retries.",
                error: "Transient OCR failure.",
              }),
            });
            client.close();
            return;
          }
          client.send({
            data: JSON.stringify({
              claimId,
              stage: "done",
              agents: { validation: "done", duplicate: "done", policy_rag: "done" },
              retryCount: 0,
              maxRetries: 3,
              message: "Audit complete.",
              claimStatus: "compliant",
            }),
          });
          client.close();
        })();
      }),
    );

    const user = userEvent.setup();
    signInReviewer();
    await renderAppAt("/submit");

    const input = screen.getByLabelText("Choose invoice files") as HTMLInputElement;
    const receipt = new File(["%PDF-1.4 clean"], "clean-taxi.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [receipt] } });
    await waitFor(() => {
      expect(screen.getByText("clean-taxi.pdf")).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText(/Claimed amount/), "1200");
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Done. All clear." })).toBeInTheDocument();
    });
  });
});
