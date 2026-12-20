import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { type ClaimDraftDto, intakeApi } from "@/api/intake";
import { orgConfigApi } from "@/api/orgConfig";
import { IntakeWorkspace } from "@/features/submit/IntakeWorkspace";
import { TooltipProvider } from "@/ui";

function makeDraft(overrides: Partial<ClaimDraftDto> = {}): ClaimDraftDto {
  return {
    id: "draft-1",
    tenant_id: "tenant-1",
    owner_id: "user-1",
    status: "active",
    category: null,
    currency: "INR",
    vendor_name: null,
    invoice_number: null,
    invoice_date: null,
    subtotal: null,
    tax_amount: null,
    total_amount: null,
    description: null,
    department: "Engineering",
    cost_center_code: "CC-100",
    vendor_gstin: null,
    buyer_gstin: null,
    line_items_json: [],
    metadata_json: {},
    declarations_json: {},
    field_provenance_json: {},
    discrepancies_json: [],
    duplicate_warnings_json: [],
    config_version_id: null,
    config_version: 1,
    submitted_claim_id: null,
    expires_at: null,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-20T10:00:00Z",
    documents: [],
    messages: [
      {
        id: "msg-1",
        draft_id: "draft-1",
        role: "assistant",
        content: "Pick a category or upload a receipt to get started.",
        widgets_json: [
          {
            widget_id: "core:category",
            field_key: "category",
            target: "core",
            label: "What type of expense is this?",
            description: null,
            field_type: "select",
            widget_hint: "select_cards",
            required: true,
            options: [
              { value: "lodging", label: "Lodging" },
              { value: "meals", label: "Meals" },
            ],
            value: null,
            document_type: null,
            source_excerpt: null,
          },
        ],
        citations_json: [],
        extracted_patch_json: {},
        created_at: "2026-12-20T10:00:00Z",
      },
    ],
    contract: null,
    core_missing_keys: ["category", "total_amount", "invoice_date"],
    unresolved_discrepancy_count: 0,
    can_submit: false,
    ...overrides,
  };
}

function renderWorkspace(onSubmitted = vi.fn()) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <IntakeWorkspace onSubmitted={onSubmitted} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("Guided IntakeWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(orgConfigApi, "listCategories").mockResolvedValue([
      {
        id: "cat-1",
        tenant_id: "tenant-1",
        code: "lodging",
        label: "Lodging",
        description: null,
        canonical_archetype: "lodging",
        aliases_json: ["hotel"],
        display_order: 10,
        requires_receipt_default: true,
        is_active: true,
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      },
    ]);
    vi.spyOn(intakeApi, "listDrafts").mockResolvedValue([]);
  });

  it("supports inline category card selection, conflict resolution, and explicit submit", async () => {
    const user = userEvent.setup();
    const onSubmitted = vi.fn();

    vi.spyOn(intakeApi, "createDraft").mockResolvedValue(makeDraft());
    const patchSpy = vi.spyOn(intakeApi, "patchDraft").mockResolvedValueOnce(
      makeDraft({
        category: "lodging",
        total_amount: "4500.00",
        invoice_date: "2026-12-10",
        vendor_name: "Taj Mumbai",
        discrepancies_json: [
          {
            field_key: "total_amount",
            label: "Total amount",
            current_value: "4500.00",
            current_source: "user_text",
            incoming_value: "5900.00",
            incoming_source: "ocr",
            resolved: false,
          },
        ],
        unresolved_discrepancy_count: 1,
        can_submit: false,
      }),
    );

    renderWorkspace(onSubmitted);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Lodging" })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Lodging" }));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith("draft-1", { category: "lodging" });
      expect(screen.getByText("Receipt vs. chat conflict")).toBeInTheDocument();
    });

    patchSpy.mockResolvedValueOnce(
      makeDraft({
        category: "lodging",
        total_amount: "5900.00",
        invoice_date: "2026-12-10",
        vendor_name: "Taj Mumbai",
        discrepancies_json: [
          {
            field_key: "total_amount",
            label: "Total amount",
            current_value: "4500.00",
            current_source: "user_text",
            incoming_value: "5900.00",
            incoming_source: "ocr",
            resolved: true,
          },
        ],
        unresolved_discrepancy_count: 0,
        core_missing_keys: [],
        can_submit: true,
        contract: {
          tenant_id: "tenant-1",
          config_version_id: null,
          config_version: 1,
          category: "lodging",
          category_label: "Lodging",
          canonical_archetype: "lodging",
          tax_regime: "india_gst",
          as_of_date: "2026-12-10",
          fields: [],
          declarations: [],
          required_attachments: [],
          applicable_rules: [],
          approval_chain: [],
          missing_required_keys: [],
          validation_errors: [],
          ready_to_submit: true,
        },
      }),
    );

    const submitSpy = vi.spyOn(intakeApi, "submitDraft").mockResolvedValue({
      draft: makeDraft({ status: "submitted" }),
      claim_id: "claim-99",
      claim_number: "CLM-20261220-001",
      claim_status: "submitted",
    });

    await user.click(screen.getByRole("button", { name: "Use 5900.00" }));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenLastCalledWith("draft-1", {
        resolve_discrepancies: [{ field_key: "total_amount", resolution: "accept_incoming" }],
      });
      expect(screen.getByRole("button", { name: "Confirm & Submit" })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: "Confirm & Submit" }));
    await waitFor(() => {
      expect(submitSpy).toHaveBeenCalledWith("draft-1", {
        acknowledge_discrepancies: false,
        enqueue_processing: false,
      });
      expect(onSubmitted).toHaveBeenCalledWith("claim-99");
    });
  });
});
