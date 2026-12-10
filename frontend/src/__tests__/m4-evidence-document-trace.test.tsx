import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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

describe("Milestone 4: Evidence, Document viewer, and Trace", () => {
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
    signInReviewer();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    mockServer.resetHandlers();
  });

  it("renders fuzzy duplicate diff with word highlighter on Evidence", async () => {
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000003/evidence");

    await waitFor(() => {
      expect(screen.getByText(/89% similarity/)).toBeInTheDocument();
    });
    expect(screen.getByText("Totals match")).toBeInTheDocument();
    expect(screen.getByText("Fuzzy match")).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(document.querySelectorAll("mark").length).toBeGreaterThan(0);
  });

  it("renders highlighted policy citations and version notes for hotel violation on Evidence", async () => {
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000004/evidence");

    await waitFor(() => {
      expect(screen.getByText("Domestic lodging rate cap")).toBeInTheDocument();
    });
    expect(screen.getByText(/capped at INR 6,000 per night/i)).toBeInTheDocument();
    expect(screen.getByText("version in force on claim date")).toBeInTheDocument();
    expect(screen.getByText("superseded on claim date")).toBeInTheDocument();
  });

  it("renders validation arithmetic mismatch on Evidence", async () => {
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000005/evidence");

    await waitFor(() => {
      expect(screen.getByText("Total mismatch")).toBeInTheDocument();
    });
  });

  it("marks low confidence fields with ? and Correct link, highlights bbox on focus, and exposes download on Document", async () => {
    const user = userEvent.setup();
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000006/document");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Extracted fields" })).toBeInTheDocument();
    });

    const downloadLink = screen.getByRole("link", { name: "Download original" });
    expect(downloadLink).toHaveAttribute("download");
    expect(screen.getAllByRole("link", { name: "Correct" }).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/\?$/).length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: /Vendor/ }));
    expect(screen.getByTestId("doc-bbox-vendor_name")).toBeInTheDocument();
  });

  it("highlights source field and bbox when hovering a linked finding on Document", async () => {
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000004/document");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Findings linked to fields" })).toBeInTheDocument();
    });

    const findingButton = screen.getByRole("button", {
      name: /Nightly hotel rate exceeds Section 3\.1 limit/,
    });
    fireEvent.mouseEnter(findingButton.closest("li") ?? findingButton);

    await waitFor(() => {
      expect(screen.getByTestId("doc-bbox-total_amount")).toBeInTheDocument();
    });
    const highlightedItem = document.querySelector('[data-highlighted="true"]');
    expect(highlightedItem).not.toBeNull();
  });

  it("renders parallel trace steps side by side and fallback model indicator", async () => {
    await renderAppAt("/claims/30000000-0000-0000-0000-000000000010/trace");

    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Workflow execution timeline" })).toBeInTheDocument();
    });

    expect(screen.getByText("fetch_from_s3")).toBeInTheDocument();
    expect(screen.getAllByText("ocr_extract").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Parallel execution/)).toBeInTheDocument();
    expect(screen.getByText("search_fingerprints")).toBeInTheDocument();
    expect(screen.getByText("retrieve_policy")).toBeInTheDocument();
    expect(screen.getAllByText("fallback model used").length).toBeGreaterThan(0);
  });

  it("shows retries, errors, and sanitized raw payloads on Trace", async () => {
    const user = userEvent.setup();
    mockServer.use(
      http.get("*/api/v1/claims/:claimId/trace", ({ params }) => {
        return HttpResponse.json({
          claimId: String(params.claimId),
          threadId: "thread-xss-check",
          totalDurationMs: 2200,
          totalTokens: 512,
          totalCostInr: 0.45,
          steps: [
            {
              id: "step-1",
              agent: "policy_rag_agent",
              tool: "retrieve_policy",
              startedAt: "2026-12-01T10:00:00Z",
              durationMs: 2200,
              tokensIn: 400,
              tokensOut: 112,
              retries: 3,
              error: "Rate limited",
              model: "gpt-4o-mini",
              usedFallback: false,
              parallelGroup: null,
              inputPreview: "query=lodging",
              outputPreview:
                'Result <script>window.__xss=1</script> <img src=x onerror="alert(1)" /> safe text',
            },
          ],
        });
      }),
    );

    const { container } = await renderAppAt("/claims/30000000-0000-0000-0000-000000000009/trace");
    await waitFor(() => {
      expect(screen.getByText("3 retries")).toBeInTheDocument();
    });
    expect(screen.getByText("Failed")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show" }));
    await waitFor(() => {
      expect(screen.getByText(/safe text/)).toBeInTheDocument();
    });
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
  });
});
