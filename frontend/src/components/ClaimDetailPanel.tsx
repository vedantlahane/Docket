import { BookOpen, Download, FileText, History } from "lucide-react";
import type {
  AgentFindingOut,
  AgentType,
  ClaimDetailOut,
  ReviewDecisionOut,
} from "../types/api";
import { ClaimProgressStepper, EmptyStateGraphic } from "./Graphics";
import { ClaimStatusBadge, RiskBadge, SeverityBadge } from "./StatusBadge";

interface ClaimDetailPanelProps {
  claim: ClaimDetailOut;
  findings: AgentFindingOut[];
  decisions: ReviewDecisionOut[];
  onDownloadDocument: (docId: string, filename: string) => void;
}

const CHECK_CATEGORY_LABEL: Record<AgentType, string> = {
  validation: "Amounts & Limits",
  duplicate: "Duplicate Check",
  policy_rag: "Policy Handbook",
  synthesis: "Overall Summary",
};

export function ClaimDetailPanel({
  claim,
  findings,
  decisions,
  onDownloadDocument,
}: ClaimDetailPanelProps) {
  const latestExtract =
    claim.extracted_records.length > 0
      ? claim.extracted_records[claim.extracted_records.length - 1]
      : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="card-flat rounded-xl p-5">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="mono text-xs font-medium text-[#6B7280]">
              {claim.claim_number}
            </div>
            <h3 className="mt-0.5 text-lg font-bold text-[#111418]">
              {claim.vendor_name || "Merchant not specified"}
            </h3>
            <p className="mt-0.5 text-xs text-[#6B7280]">
              Receipt {claim.invoice_number || "N/A"} · {claim.invoice_date || "Date not provided"}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <ClaimStatusBadge status={claim.status} />
            <RiskBadge risk={claim.risk_level} />
          </div>
        </div>

        <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3">
            <div className="text-[11px] font-medium text-[#6B7280]">Category</div>
            <div className="mt-0.5 text-sm font-semibold capitalize text-[#111418]">
              {claim.category.replace(/_/g, " ")}
            </div>
          </div>
          <div className="rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3">
            <div className="text-[11px] font-medium text-[#6B7280]">Subtotal &amp; Tax</div>
            <div className="num mono mt-0.5 text-sm font-semibold text-[#374151]">
              {claim.subtotal} + {claim.tax_amount}
            </div>
          </div>
          <div className="rounded-lg border border-[#059669]/25 bg-[#059669]/6 p-3">
            <div className="text-[11px] font-medium text-[#047857]">Total Amount</div>
            <div className="num mono mt-0.5 text-base font-bold text-[#111418]">
              {claim.total_amount} {claim.currency}
            </div>
          </div>
        </div>

        <div className="mb-4">
          <ClaimProgressStepper
            status={claim.status}
            passedReceiptCheck={latestExtract ? latestExtract.passed_quality_gate : null}
          />
        </div>

        {claim.description && (
          <div className="mb-4 rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3">
            <div className="mb-1 text-[11px] font-semibold text-[#6B7280]">
              Business Purpose
            </div>
            <div className="text-xs text-[#374151]">{claim.description}</div>
          </div>
        )}

        {claim.line_items.length > 0 && (
          <div className="mb-4">
            <div className="mb-2 text-xs font-semibold text-[#374151]">
              Itemized Breakdown ({claim.line_items.length})
            </div>
            <div className="overflow-x-auto rounded-lg border border-[#E5E7EB]">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-[#F8F9FB] text-[11px] font-semibold text-[#6B7280]">
                  <tr>
                    <th className="px-3 py-2">Item</th>
                    <th className="px-3 py-2">Qty</th>
                    <th className="px-3 py-2">Unit Price</th>
                    <th className="px-3 py-2 text-right">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5E7EB]">
                  {claim.line_items.map((item) => (
                    <tr key={item.id}>
                      <td className="px-3 py-2 text-[#111418]">{item.description}</td>
                      <td className="num mono px-3 py-2 text-[#6B7280]">{item.quantity}</td>
                      <td className="num mono px-3 py-2 text-[#6B7280]">{item.unit_price}</td>
                      <td className="num mono px-3 py-2 text-right font-semibold text-[#111418]">
                        {item.amount}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 border-t border-[#E5E7EB] pt-4 sm:grid-cols-2">
          <div>
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-[#374151]">
              <FileText className="h-3.5 w-3.5 text-[#6B7280]" />
              <span>Receipts &amp; Files ({claim.documents.length})</span>
            </div>
            {claim.documents.length === 0 ? (
              <div className="text-xs text-[#6B7280]">No receipts uploaded.</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {claim.documents.map((doc) => (
                  <button
                    key={doc.id}
                    type="button"
                    className="btn-outline py-1 text-xs"
                    onClick={() => onDownloadDocument(doc.id, doc.filename)}
                  >
                    <Download className="h-3.5 w-3.5 text-[#059669]" />
                    <span>{doc.filename}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div>
            <div className="mb-1.5 text-xs font-semibold text-[#374151]">
              Receipt Readability
            </div>
            {claim.extracted_records.length === 0 ? (
              <div className="text-xs text-[#6B7280]">Not checked yet.</div>
            ) : (
              claim.extracted_records.map((rec) => (
                <div key={rec.id} className="text-xs text-[#374151]">
                  <span
                    className={`mr-2 inline-block rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      rec.passed_quality_gate
                        ? "bg-[#059669]/10 text-[#047857]"
                        : "bg-[#111418] text-[#FFFFFF]"
                    }`}
                  >
                    {rec.passed_quality_gate ? "Verified" : "Needs Details"}
                  </span>
                  {rec.missing_fields.length > 0 && (
                    <span className="text-[#6B7280]">
                      Missing: {rec.missing_fields.join(", ")}
                    </span>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      <div className="card-flat rounded-xl p-5">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-[#111418]">Policy &amp; Compliance Checks</h3>
            <p className="text-xs text-[#6B7280]">
              Automated verification against receipts, duplicates, and company rules.
            </p>
          </div>
          <span className="rounded-md bg-[#F1F3F6] px-2 py-0.5 text-xs font-medium text-[#374151]">
            {findings.length} checks
          </span>
        </div>

        {findings.length === 0 ? (
          <EmptyStateGraphic message="No policy checks recorded yet. Submit or run a check to review results." />
        ) : (
          <div className="flex flex-col gap-2.5">
            {findings.map((finding) => (
              <div
                key={finding.id}
                className={`rounded-lg border p-3.5 ${
                  finding.severity === "violation" || finding.severity === "critical"
                    ? "border-[#111418]/25 bg-[#F8F9FB]"
                    : "border-[#E5E7EB] bg-[#FFFFFF]"
                }`}
              >
                <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <strong className="text-xs font-semibold text-[#111418]">
                      {finding.title}
                    </strong>
                    <span className="rounded bg-[#F1F3F6] px-1.5 py-0.5 text-[11px] text-[#6B7280]">
                      {CHECK_CATEGORY_LABEL[finding.agent_type] || finding.agent_type}
                    </span>
                  </div>
                  <SeverityBadge severity={finding.severity} />
                </div>
                <p className="m-0 text-xs leading-relaxed text-[#4B5563]">
                  {finding.explanation}
                </p>
                {finding.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {finding.citations.map((cit, cIdx) => (
                      <span
                        key={`${finding.id}-cit-${cIdx}`}
                        className="inline-flex items-center gap-1.5 rounded-md border border-[#059669]/25 bg-[#059669]/8 px-2 py-0.5 text-[11px] font-medium text-[#047857]"
                      >
                        <BookOpen className="h-3 w-3" />
                        {cit.policy_title || "Policy"} ({cit.version || "v?"}) ·{" "}
                        {cit.section || "Section"} · p.{cit.page_number ?? "?"}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {decisions.length > 0 && (
        <div className="card-flat rounded-xl p-5">
          <div className="mb-3 flex items-center gap-2">
            <History className="h-4 w-4 text-[#6B7280]" />
            <h3 className="text-sm font-bold text-[#111418]">Decision History</h3>
          </div>
          <div className="flex flex-col gap-2">
            {decisions.map((dec) => (
              <div
                key={dec.id}
                className="rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <strong className="capitalize text-[#111418]">
                    {dec.action.replace(/_/g, " ")}
                  </strong>
                  <span className="text-[#6B7280]">
                    {dec.previous_status.replace(/_/g, " ")} →{" "}
                    {dec.new_status.replace(/_/g, " ")}
                  </span>
                </div>
                {dec.notes && <div className="mt-1 text-[#4B5563]">{dec.notes}</div>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
