import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Docket React App", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders sign-in page and allows employee login and expense submission", async () => {
    const mockFetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();

      if (url.endsWith("/auth/login") && method === "POST") {
        return jsonResponse({
          access_token: "jwt-emp-token",
          token_type: "bearer",
          expires_in_seconds: 3600,
          user: {
            id: "u-1",
            email: "alice@example.com",
            full_name: "Alice Employee",
            role: "employee",
            is_active: true,
            created_at: "2026-12-08T00:00:00Z",
          },
        });
      }
      if (url.includes("/notifications")) return jsonResponse([]);
      if (url.endsWith("/ready")) {
        return jsonResponse({
          status: "ready",
          checks: { database: true, storage: true, queue: true, faiss_vector_store: true },
          faiss_indexed_vectors: 4,
        });
      }
      if (url.includes("/claims?") && method === "GET") {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
      }
      if (url.endsWith("/claims") && method === "POST") {
        return jsonResponse(
          {
            id: "c-1",
            claim_number: "CLM-20261208-AAA111",
            submitter_id: "u-1",
            status: "submitted",
            risk_level: null,
            vendor_name: "Marriott",
            invoice_number: "M-10",
            invoice_date: "2026-12-01",
            currency: "USD",
            subtotal: "100.00",
            tax_amount: "10.00",
            total_amount: "110.00",
            category: "lodging",
            description: "Workshop stay",
            idempotency_key: null,
            fingerprint: "fp",
            line_items: [],
            documents: [],
            extracted_records: [],
            created_at: "2026-12-08T00:00:00Z",
            updated_at: "2026-12-08T00:00:00Z",
          },
          201
        );
      }
      if (url.endsWith("/claims/c-1/process") && method === "POST") {
        return jsonResponse({
          claim_id: "c-1",
          claim_number: "CLM-20261208-AAA111",
          status: "compliant",
          risk_level: "low",
          passed_quality_gate: true,
          findings_count: 4,
          duration_ms: 12.5,
          token_usage: { total_tokens: 0 },
          checkpoint_thread_id: "t-1",
          trace: [],
        });
      }
      if (url.endsWith("/claims/c-1") && method === "GET") {
        return jsonResponse({
          id: "c-1",
          claim_number: "CLM-20261208-AAA111",
          submitter_id: "u-1",
          status: "compliant",
          risk_level: "low",
          vendor_name: "Marriott",
          invoice_number: "M-10",
          invoice_date: "2026-12-01",
          currency: "USD",
          subtotal: "100.00",
          tax_amount: "10.00",
          total_amount: "110.00",
          category: "lodging",
          description: "Workshop stay",
          idempotency_key: null,
          fingerprint: "fp",
          line_items: [],
          documents: [],
          extracted_records: [],
          created_at: "2026-12-08T00:00:00Z",
          updated_at: "2026-12-08T00:00:00Z",
        });
      }
      if (url.endsWith("/findings") || url.endsWith("/decisions")) {
        return jsonResponse([]);
      }
      return jsonResponse({});
    });

    render(<App />);

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StrongPass123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByRole("heading", { name: "Submit Expense" })).toBeInTheDocument();
    expect(screen.queryByText("Company Policies")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Vendor Name"), { target: { value: "Marriott" } });
    fireEvent.change(screen.getByLabelText("Total Amount *"), { target: { value: "110.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit Expense" }));

    await waitFor(() => {
      expect(screen.getByText(/Submitted CLM-20261208-AAA111/i)).toBeInTheDocument();
    });
    expect(mockFetch).toHaveBeenCalled();
  });

  it("loads finance review queue, displays policy citations, and approves expense", async () => {
    localStorage.setItem("docket_token", "jwt-rev-token");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();

      if (url.endsWith("/auth/me")) {
        return jsonResponse({
          id: "rev-1",
          email: "rev@example.com",
          full_name: "Finance Reviewer",
          role: "reviewer",
          is_active: true,
          created_at: "2026-12-08T00:00:00Z",
        });
      }
      if (url.includes("/notifications")) return jsonResponse([]);
      if (url.endsWith("/ready")) {
        return jsonResponse({
          status: "ready",
          checks: { database: true, storage: true, queue: true, faiss_vector_store: true },
          faiss_indexed_vectors: 10,
        });
      }
      if (url.includes("/reviews/queue")) {
        return jsonResponse({
          items: [
            {
              id: "c-2",
              claim_number: "CLM-20261208-REV222",
              submitter_id: "u-1",
              status: "non_compliant",
              risk_level: "medium",
              vendor_name: "Hilton",
              invoice_number: "H-20",
              invoice_date: "2026-12-01",
              currency: "USD",
              total_amount: "320.00",
              category: "lodging",
              created_at: "2026-12-08T00:00:00Z",
              updated_at: "2026-12-08T00:00:00Z",
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        });
      }
      if (url.includes("/audit/events")) return jsonResponse([]);
      if (url.endsWith("/claims/c-2")) {
        return jsonResponse({
          id: "c-2",
          claim_number: "CLM-20261208-REV222",
          submitter_id: "u-1",
          status: "non_compliant",
          risk_level: "medium",
          vendor_name: "Hilton",
          invoice_number: "H-20",
          invoice_date: "2026-12-01",
          currency: "USD",
          subtotal: "300.00",
          tax_amount: "20.00",
          total_amount: "320.00",
          category: "lodging",
          description: "Conference hotel",
          idempotency_key: null,
          fingerprint: "fp2",
          line_items: [],
          documents: [],
          extracted_records: [],
          created_at: "2026-12-08T00:00:00Z",
          updated_at: "2026-12-08T00:00:00Z",
        });
      }
      if (url.endsWith("/claims/c-2/findings")) {
        return jsonResponse([
          {
            id: "f-1",
            claim_id: "c-2",
            agent_type: "policy_rag",
            severity: "violation",
            rule_code: "LODGING_MAX_250",
            title: "Expense exceeds lodging cap",
            explanation: "320.00 exceeds 250.00 nightly limit.",
            citations: [
              {
                policy_title: "Global Travel Policy",
                version: "v3.0",
                section: "1. Hotel Lodging Limits",
                page_number: 1,
              },
            ],
            structured_output: {},
            created_at: "2026-12-08T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/reviews/claims/c-2/decisions")) return jsonResponse([]);
      if (url.endsWith("/reviews/claims/c-2/decision") && method === "POST") {
        return jsonResponse({
          id: "dec-1",
          claim_id: "c-2",
          reviewer_id: "rev-1",
          action: "approve",
          previous_status: "non_compliant",
          new_status: "approved",
          notes: "VP exception approved",
          corrected_fields: null,
          created_at: "2026-12-08T00:00:00Z",
        });
      }
      return jsonResponse({});
    });

    render(<App />);

    const claimCell = await screen.findByText("CLM-20261208-REV222");
    fireEvent.click(claimCell);

    expect(await screen.findByText("Expense exceeds lodging cap")).toBeInTheDocument();
    expect(screen.getByText(/Global Travel Policy/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Decision Notes"), {
      target: { value: "VP exception approved" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/Decision saved \(approve\) on CLM-20261208-REV222/i)).toBeInTheDocument();
  });

  it("renders policy management, rule approval, and handbook search for admin", async () => {
    localStorage.setItem("docket_token", "jwt-admin-token");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/me")) {
        return jsonResponse({
          id: "adm-1",
          email: "admin@example.com",
          full_name: "Policy Admin",
          role: "admin",
          is_active: true,
          created_at: "2026-12-08T00:00:00Z",
        });
      }
      if (url.includes("/notifications")) return jsonResponse([]);
      if (url.endsWith("/ready")) {
        return jsonResponse({
          status: "ready",
          checks: { database: true, storage: true, queue: true, faiss_vector_store: true },
          faiss_indexed_vectors: 5,
        });
      }
      if (url.includes("/policies?active_only")) return jsonResponse([]);
      if (url.endsWith("/rules/r-1/verify")) {
        return jsonResponse({
          id: "r-1",
          policy_id: "p-1",
          rule_code: "AUTO_LODGING_1",
          name: "Lodging Rule",
          category: "lodging",
          max_amount: "250.00",
          currency: "USD",
          requires_receipt_over: "25.00",
          approval_role_required: "reviewer",
          effective_date: "2026-01-01",
          is_verified: true,
          is_active: true,
          conditions_json: {},
          created_at: "2026-12-08T00:00:00Z",
        });
      }
      if (url.includes("/rules")) {
        return jsonResponse([
          {
            id: "r-1",
            policy_id: "p-1",
            rule_code: "AUTO_LODGING_1",
            name: "Lodging Rule",
            category: "lodging",
            max_amount: "250.00",
            currency: "USD",
            requires_receipt_over: "25.00",
            approval_role_required: "reviewer",
            effective_date: "2026-01-01",
            is_verified: false,
            is_active: true,
            conditions_json: {},
            created_at: "2026-12-08T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/policies/search")) {
        return jsonResponse({
          query: "hotel cap",
          hits: [
            {
              chunk_id: "ch-1",
              policy_id: "p-1",
              policy_title: "Travel Policy",
              version: "v1.0",
              category: "lodging",
              effective_date: "2026-01-01",
              section: "3.1 Lodging",
              page_number: 2,
              score: 0.942,
              content: "Hotel lodging limit is 250 USD.",
            },
          ],
        });
      }
      return jsonResponse({});
    });

    render(<App />);

    expect(await screen.findByText("Upload Company Policy")).toBeInTheDocument();
    expect(screen.getByText("Lodging Rule")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve Rule" }));
    expect(await screen.findByText(/Approved rule Lodging Rule/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search Topic or Question"), {
      target: { value: "hotel cap" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Handbook" }));
    expect(await screen.findByText("Hotel lodging limit is 250 USD.")).toBeInTheDocument();
  });
});
