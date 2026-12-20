import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProposalsTab } from "@/features/org-config/ProposalsTab";

function makeProposal(overrides?: { status?: string; itemStatus?: string }) {
  return {
    id: "prop-1",
    tenant_id: "org-1",
    policy_id: "pol-1",
    policy_title: "Nova Travel Policy",
    policy_version: "v1.0",
    base_config_version_id: null,
    base_config_version: null,
    status: overrides?.status ?? "draft",
    compiler_engine: "deterministic",
    source_chunk_hashes_json: { "chk-1": "abc123" },
    diff_summary_json: {
      create: 1,
      update: 0,
      conflict: 0,
      unchanged: 0,
      skipped_unchanged_chunks: 0,
    },
    summary: "Compiled from Nova Travel Policy (v1.0)",
    warnings_json: [],
    created_by: "admin-1",
    reviewed_by: null,
    reviewed_at: null,
    published_config_version_id: null,
    created_at: "2026-12-20T12:00:00Z",
    updated_at: "2026-12-20T12:00:00Z",
    items: [
      {
        id: "item-1",
        proposal_id: "prop-1",
        tenant_id: "org-1",
        item_type: "attachment",
        operation: "create",
        target_key: "attachment:lodging:payment_proof",
        title: "Attachment: Proof of Payment (lodging)",
        proposed_payload_json: {
          category_code: "lodging",
          field_key: "payment_proof",
          kind: "attachment",
          required_when: { field: "claim.total_amount", op: "gt", value: 50000 },
        },
        existing_payload_json: null,
        source_chunk_id: "chk-1",
        source_section: "Section 1.1",
        source_page: 1,
        source_excerpt: "Proof of payment is required when the expense exceeds INR 50000.",
        citation_verified: true,
        confidence: 0.86,
        status: overrides?.itemStatus ?? "pending",
        reviewer_note: null,
        published_entity_id: null,
        created_at: "2026-12-20T12:00:00Z",
        updated_at: "2026-12-20T12:00:00Z",
      },
    ],
  };
}

describe("ProposalsTab", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reviews a staged policy proposal, approves verified items, and publishes", async () => {
    let current = makeProposal({ status: "draft", itemStatus: "pending" });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/policies?active_only=true")) {
        return new Response(
          JSON.stringify([
            {
              id: "pol-1",
              title: "Nova Travel Policy",
              category: "lodging",
              version: "v1.0",
              status: "indexed",
              effective_date: "2026-01-01",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/org/proposals") && method === "GET") {
        return new Response(JSON.stringify([current]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/org/proposals/prop-1/bulk-decide") && method === "POST") {
        current = makeProposal({ status: "draft", itemStatus: "approved" });
        return new Response(JSON.stringify(current), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/org/proposals/prop-1/publish") && method === "POST") {
        current = makeProposal({ status: "published", itemStatus: "published" });
        return new Response(
          JSON.stringify({
            proposal: current,
            applied_counts: { attachment: 1 },
            published_config_version: 1,
            published_config_version_id: "ver-1",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ detail: `Unhandled ${method} ${url}` }), {
        status: 404,
      });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <ProposalsTab />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Attachment: Proof of Payment (lodging)")).toBeInTheDocument();
    expect(screen.getByText("citation verified")).toBeInTheDocument();
    expect(
      screen.getByText(/Proof of payment is required when the expense exceeds INR 50000\./),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve verified" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Publish approved (1)" })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: "Publish approved (1)" }));
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /Publish approved/ })).not.toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();
  });
});
