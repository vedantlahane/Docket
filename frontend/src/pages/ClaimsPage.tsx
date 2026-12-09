import { AnimatePresence, motion } from "framer-motion";
import {
  Bell,
  CheckCircle2,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiError, docketApi } from "../api/client";
import { ClaimDetailPanel } from "../components/ClaimDetailPanel";
import { EmptyStateGraphic, SpendAnalyticsChart } from "../components/Graphics";
import { MotionCard, StaggerGrid } from "../components/MotionPrimitives";
import { ClaimStatusBadge, RiskBadge } from "../components/StatusBadge";
import { useAuth } from "../context/AuthContext";
import type {
  AgentFindingOut,
  ClaimDetailOut,
  ClaimLineItemIn,
  ClaimSummaryOut,
  DocumentType,
  NotificationOut,
  ReviewDecisionOut,
} from "../types/api";

interface ClaimsPageProps {
  onNotificationsChanged: () => void;
}

const CATEGORIES = [
  "lodging",
  "meals",
  "airfare",
  "ground_transport",
  "software",
  "equipment",
  "other",
];

function createRequestKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function ClaimsPage({ onNotificationsChanged }: ClaimsPageProps) {
  const { token, user } = useAuth();
  const [claims, setClaims] = useState<ClaimSummaryOut[]>([]);
  const [notifications, setNotifications] = useState<NotificationOut[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<ClaimDetailOut | null>(null);
  const [findings, setFindings] = useState<AgentFindingOut[]>([]);
  const [decisions, setDecisions] = useState<ReviewDecisionOut[]>([]);

  // Expense form state
  const [vendorName, setVendorName] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [category, setCategory] = useState("lodging");
  const [currency, setCurrency] = useState("USD");
  const [subtotal, setSubtotal] = useState("0.00");
  const [taxAmount, setTaxAmount] = useState("0.00");
  const [totalAmount, setTotalAmount] = useState("0.00");
  const [description, setDescription] = useState("");
  const [runImmediately, setRunImmediately] = useState(true);
  const [docType, setDocType] = useState<DocumentType>("invoice");
  const [file, setFile] = useState<File | null>(null);
  const [lineItems, setLineItems] = useState<ClaimLineItemIn[]>([]);

  // Missing details correction state
  const [corrVendor, setCorrVendor] = useState("");
  const [corrInvoiceNo, setCorrInvoiceNo] = useState("");
  const [corrDate, setCorrDate] = useState("");
  const [corrTotal, setCorrTotal] = useState("");
  const [corrNotes, setCorrNotes] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadClaimsAndNotifs = useCallback(async () => {
    if (!token) return;
    try {
      const [claimList, notifList] = await Promise.all([
        docketApi.listClaims(token, { limit: 50 }),
        docketApi.listNotifications(token),
      ]);
      setClaims(Array.isArray(claimList.items) ? claimList.items : []);
      setNotifications(Array.isArray(notifList) ? notifList : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load expenses.");
    }
  }, [token]);

  const loadSelectedClaim = useCallback(
    async (claimId: string) => {
      if (!token) return;
      try {
        const [detail, claimFindings, claimDecisions] = await Promise.all([
          docketApi.getClaim(token, claimId),
          docketApi.getClaimFindings(token, claimId),
          docketApi.listClaimDecisions(token, claimId),
        ]);
        setSelectedDetail(detail);
        setFindings(Array.isArray(claimFindings) ? claimFindings : []);
        setDecisions(Array.isArray(claimDecisions) ? claimDecisions : []);
        setCorrVendor(detail.vendor_name || "");
        setCorrInvoiceNo(detail.invoice_number || "");
        setCorrDate(detail.invoice_date || "");
        setCorrTotal(detail.total_amount || "");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load expense details.");
      }
    },
    [token]
  );

  useEffect(() => {
    void loadClaimsAndNotifs();
  }, [loadClaimsAndNotifs]);

  useEffect(() => {
    if (selectedId) {
      void loadSelectedClaim(selectedId);
    }
  }, [selectedId, loadSelectedClaim]);

  function addLineItem() {
    setLineItems((prev) => [
      ...prev,
      { description: "", quantity: "1", unit_price: "0.00", amount: "0.00", category },
    ]);
  }

  function updateLineItem(idx: number, patch: Partial<ClaimLineItemIn>) {
    setLineItems((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  }

  function removeLineItem(idx: number) {
    setLineItems((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleSubmitClaim(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const created = await docketApi.submitClaim(
        token,
        {
          vendor_name: vendorName.trim() || null,
          invoice_number: invoiceNumber.trim() || null,
          invoice_date: invoiceDate || null,
          currency: currency.toUpperCase(),
          subtotal,
          tax_amount: taxAmount,
          total_amount: totalAmount,
          category,
          description: description.trim() || null,
          line_items: lineItems.filter((li) => li.description.trim().length > 0),
          enqueue_processing: !runImmediately,
        },
        createRequestKey()
      );

      if (file) {
        await docketApi.uploadClaimDocument(token, created.id, file, docType);
      }

      if (runImmediately) {
        const proc = await docketApi.processClaimNow(token, created.id);
        setNotice(
          `Submitted ${created.claim_number} — policy check result: ${proc.status.replace(/_/g, " ")}.`
        );
      } else {
        setNotice(`Submitted ${created.claim_number} for review.`);
      }

      setVendorName("");
      setInvoiceNumber("");
      setInvoiceDate("");
      setDescription("");
      setFile(null);
      setLineItems([]);
      await loadClaimsAndNotifs();
      setSelectedId(created.id);
      await loadSelectedClaim(created.id);
      onNotificationsChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit expense.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunAudit(claimId: string) {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await docketApi.processClaimNow(token, claimId);
      setNotice(`Checked ${res.claim_number} — status: ${res.status.replace(/_/g, " ")}.`);
      await loadClaimsAndNotifs();
      await loadSelectedClaim(claimId);
      onNotificationsChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to run policy check.");
    } finally {
      setBusy(false);
    }
  }

  async function handleManualCorrection(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !selectedDetail) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await docketApi.submitManualCorrection(token, selectedDetail.id, {
        vendor_name: corrVendor.trim() || null,
        invoice_number: corrInvoiceNo.trim() || null,
        invoice_date: corrDate || null,
        total_amount: corrTotal || null,
        notes: corrNotes.trim() || "Updated expense details",
        requeue_processing: true,
      });
      setNotice(`Saved details for ${selectedDetail.claim_number} and queued for re-check.`);
      setCorrNotes("");
      await loadClaimsAndNotifs();
      await loadSelectedClaim(selectedDetail.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update details.");
    } finally {
      setBusy(false);
    }
  }

  async function handleMarkRead(notifId: string) {
    if (!token) return;
    try {
      await docketApi.markNotificationRead(token, notifId);
      await loadClaimsAndNotifs();
      onNotificationsChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark notification read.");
    }
  }

  async function handleDownload(docId: string, filename: string) {
    if (!token) return;
    try {
      const blob = await docketApi.downloadDocumentBlob(token, docId);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to download file.");
    }
  }

  const actionRequiredCount = claims.filter((c) =>
    ["needs_manual_correction", "needs_information", "clarification_requested"].includes(
      c.status
    )
  ).length;
  const approvedCount = claims.filter((c) => c.status === "approved").length;
  const totalVolume = claims.reduce((sum, c) => sum + Number(c.total_amount || 0), 0);

  const canManualCorrect =
    selectedDetail &&
    ["needs_manual_correction", "needs_information", "clarification_requested"].includes(
      selectedDetail.status
    );

  return (
    <div className="flex flex-col gap-5">
      <StaggerGrid className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Total Expenses</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {claims.length}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">
            {user?.role === "employee" ? "Your submissions" : "All submissions"}
          </div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Total Amount</div>
          <div className="num mono mt-1.5 text-2xl font-bold text-[#111418]">
            ${totalVolume.toFixed(2)}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Submitted reimbursements</div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Needs Attention</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {actionRequiredCount}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Missing receipt or info</div>
        </MotionCard>

        <MotionCard className="border-[#059669]/25 bg-[#059669]/4 p-4">
          <div className="text-xs font-medium text-[#047857]">Approved</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#059669]">
            {approvedCount}
          </div>
          <div className="mt-1 text-[11px] text-[#047857]">Cleared for payout</div>
        </MotionCard>
      </StaggerGrid>

      <AnimatePresence>
        {error && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="rounded-lg border border-[#111418]/25 bg-[#FFFFFF] px-4 py-3 text-xs font-medium text-[#111418]"
          >
            {error}
          </motion.div>
        )}
        {notice && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="flex items-center gap-2 rounded-lg border border-[#059669]/30 bg-[#059669]/8 px-4 py-3 text-xs font-medium text-[#047857]"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0 text-[#059669]" />
            <span>{notice}</span>
          </motion.div>
        )}
      </AnimatePresence>

      {notifications.length > 0 && (
        <div className="card-flat rounded-xl p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Bell className="h-4 w-4 text-[#059669]" />
              <h2 className="text-sm font-bold text-[#111418]">Recent Updates</h2>
            </div>
            <span className="rounded-md bg-[#059669]/10 px-2 py-0.5 text-[11px] font-semibold text-[#047857]">
              {notifications.filter((n) => !n.is_read).length} unread
            </span>
          </div>
          <div className="flex flex-col gap-2">
            {notifications.slice(0, 4).map((notif) => (
              <div
                key={notif.id}
                className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] px-3.5 py-2.5 text-xs ${
                  notif.is_read ? "opacity-60" : ""
                }`}
              >
                <span className="text-[#374151]">{notif.message}</span>
                {!notif.is_read && (
                  <button
                    type="button"
                    className="btn-outline py-1 text-[11px]"
                    onClick={() => void handleMarkRead(notif.id)}
                  >
                    Mark read
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[1fr_1fr]">
        <div className="card-flat rounded-xl p-5">
          <div className="mb-4">
            <h2 className="text-base font-bold text-[#111418]">Submit Expense</h2>
            <p className="mt-0.5 text-xs text-[#6B7280]">
              Enter merchant details and attach a receipt for automatic policy verification.
            </p>
          </div>

          <form onSubmit={handleSubmitClaim} className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <div>
              <label htmlFor="claim-vendor" className="mb-1 block text-xs font-semibold text-[#374151]">
                Vendor Name
              </label>
              <input
                id="claim-vendor"
                value={vendorName}
                onChange={(e) => setVendorName(e.target.value)}
                placeholder="Marriott Downtown"
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="claim-inv-no" className="mb-1 block text-xs font-semibold text-[#374151]">
                Receipt / Invoice Number
              </label>
              <input
                id="claim-inv-no"
                value={invoiceNumber}
                onChange={(e) => setInvoiceNumber(e.target.value)}
                placeholder="INV-2026-001"
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="claim-inv-date" className="mb-1 block text-xs font-semibold text-[#374151]">
                Date
              </label>
              <input
                id="claim-inv-date"
                type="date"
                value={invoiceDate}
                onChange={(e) => setInvoiceDate(e.target.value)}
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="claim-category" className="mb-1 block text-xs font-semibold text-[#374151]">
                Category
              </label>
              <select
                id="claim-category"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="input-clean capitalize"
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="claim-subtotal" className="mb-1 block text-xs font-semibold text-[#374151]">
                Subtotal
              </label>
              <input
                id="claim-subtotal"
                type="number"
                step="0.01"
                min="0"
                value={subtotal}
                onChange={(e) => setSubtotal(e.target.value)}
                className="input-clean mono"
              />
            </div>

            <div>
              <label htmlFor="claim-tax" className="mb-1 block text-xs font-semibold text-[#374151]">
                Tax
              </label>
              <input
                id="claim-tax"
                type="number"
                step="0.01"
                min="0"
                value={taxAmount}
                onChange={(e) => setTaxAmount(e.target.value)}
                className="input-clean mono"
              />
            </div>

            <div>
              <label htmlFor="claim-total" className="mb-1 block text-xs font-semibold text-[#374151]">
                Total Amount *
              </label>
              <input
                id="claim-total"
                type="number"
                step="0.01"
                min="0"
                required
                value={totalAmount}
                onChange={(e) => setTotalAmount(e.target.value)}
                className="input-clean mono"
              />
            </div>

            <div>
              <label htmlFor="claim-currency" className="mb-1 block text-xs font-semibold text-[#374151]">
                Currency
              </label>
              <input
                id="claim-currency"
                maxLength={3}
                value={currency}
                onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                className="input-clean mono"
              />
            </div>

            <div className="col-span-full">
              <label htmlFor="claim-desc" className="mb-1 block text-xs font-semibold text-[#374151]">
                Business Purpose
              </label>
              <textarea
                id="claim-desc"
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Client workshop lodging or travel details"
                className="input-clean"
              />
            </div>

            <div className="col-span-full">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-xs font-semibold text-[#374151]">
                  Itemized Breakdown ({lineItems.length})
                </span>
                <button type="button" className="btn-outline py-1 text-xs" onClick={addLineItem}>
                  <Plus className="h-3.5 w-3.5" />
                  <span>Add Item</span>
                </button>
              </div>
              <div className="flex flex-col gap-2">
                {lineItems.map((item, idx) => (
                  <div key={`li-${idx}`} className="flex items-center gap-2">
                    <input
                      placeholder="Item description"
                      value={item.description}
                      onChange={(e) => updateLineItem(idx, { description: e.target.value })}
                      className="input-clean flex-1"
                    />
                    <input
                      type="number"
                      step="0.01"
                      placeholder="Amount"
                      value={item.amount}
                      onChange={(e) =>
                        updateLineItem(idx, {
                          amount: e.target.value,
                          unit_price: e.target.value,
                        })
                      }
                      className="input-clean mono w-28"
                    />
                    <button
                      type="button"
                      className="btn-outline p-2"
                      aria-label="Remove item"
                      onClick={() => removeLineItem(idx)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <label htmlFor="claim-doc-type" className="mb-1 block text-xs font-semibold text-[#374151]">
                Attachment Type
              </label>
              <select
                id="claim-doc-type"
                value={docType}
                onChange={(e) => setDocType(e.target.value as DocumentType)}
                className="input-clean"
              >
                <option value="invoice">Invoice / Receipt</option>
                <option value="reimbursement_form">Reimbursement Form</option>
                <option value="supporting">Supporting Document</option>
              </select>
            </div>

            <div>
              <label htmlFor="claim-file" className="mb-1 block text-xs font-semibold text-[#374151]">
                Attach Receipt
              </label>
              <div className="flex items-center gap-2 rounded-lg border border-dashed border-[#D1D5DB] bg-[#F8F9FB] px-3 py-2">
                <Upload className="h-4 w-4 shrink-0 text-[#6B7280]" />
                <input
                  id="claim-file"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.txt,.md,.docx"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-[#374151]"
                />
              </div>
            </div>

            <div className="col-span-full">
              <label className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] px-3.5 py-2.5 text-xs font-medium text-[#374151]">
                <input
                  type="checkbox"
                  checked={runImmediately}
                  onChange={(e) => setRunImmediately(e.target.checked)}
                  className="accent-[#059669]"
                />
                <span>Check against company policy automatically on submit</span>
              </label>
            </div>

            <div className="col-span-full">
              <button type="submit" className="btn-accent w-full py-2.5" disabled={busy}>
                {busy ? "Submitting..." : "Submit Expense"}
              </button>
            </div>
          </form>
        </div>

        <div className="flex flex-col gap-5">
          <div className="card-flat rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-[#111418]">Spending by Category</h2>
                <p className="text-xs text-[#6B7280]">Summary across submitted expenses</p>
              </div>
            </div>
            <SpendAnalyticsChart claims={claims} />
          </div>

          <div className="card-flat rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-[#111418]">
                  Expense History ({claims.length})
                </h2>
                <p className="text-xs text-[#6B7280]">
                  Click a row to view receipt verification and policy checks.
                </p>
              </div>
              <button
                type="button"
                className="btn-outline py-1 text-xs"
                onClick={() => void loadClaimsAndNotifs()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Refresh</span>
              </button>
            </div>

            {claims.length === 0 ? (
              <EmptyStateGraphic message="No expenses submitted yet. Use the form on the left to submit your first receipt." />
            ) : (
              <div className="overflow-x-auto rounded-lg border border-[#E5E7EB]">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-[#F8F9FB] text-[11px] font-semibold text-[#6B7280]">
                    <tr>
                      <th className="px-3 py-2.5">Expense</th>
                      <th className="px-3 py-2.5">Vendor</th>
                      <th className="px-3 py-2.5">Amount</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5">Risk</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5E7EB]">
                    {claims.map((claim) => (
                      <tr
                        key={claim.id}
                        onClick={() => setSelectedId(claim.id)}
                        className={`cursor-pointer transition-colors ${
                          selectedId === claim.id
                            ? "bg-[#059669]/8"
                            : "hover:bg-[#F8F9FB]"
                        }`}
                      >
                        <td className="px-3 py-2.5">
                          <div className="mono font-semibold text-[#111418]">
                            {claim.claim_number}
                          </div>
                          <div className="text-[11px] capitalize text-[#6B7280]">
                            {claim.category.replace(/_/g, " ")}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-[#374151]">
                          {claim.vendor_name || "—"}
                        </td>
                        <td className="num mono px-3 py-2.5 font-semibold text-[#111418]">
                          {claim.total_amount} {claim.currency}
                        </td>
                        <td className="px-3 py-2.5">
                          <ClaimStatusBadge status={claim.status} />
                        </td>
                        <td className="px-3 py-2.5">
                          <RiskBadge risk={claim.risk_level} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>

      {selectedDetail && (
        <div className="flex flex-col gap-4">
          {selectedDetail.status === "submitted" && (
            <div className="card-flat flex flex-wrap items-center justify-between gap-3 rounded-xl px-5 py-3.5">
              <span className="text-xs text-[#4B5563]">
                This expense is waiting for an automated policy check.
              </span>
              <button
                type="button"
                className="btn-accent py-1.5 text-xs"
                disabled={busy}
                onClick={() => void handleRunAudit(selectedDetail.id)}
              >
                Run Policy Check
              </button>
            </div>
          )}

          {canManualCorrect && (
            <div className="card-flat rounded-xl border-[#111418]/25 p-5">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-[#111418]">Update Missing Details</h3>
                  <p className="text-xs text-[#6B7280]">
                    Fill in missing receipt information to re-submit this expense for review.
                  </p>
                </div>
                <span className="rounded-md bg-[#111418] px-2.5 py-0.5 text-[11px] font-semibold text-[#FFFFFF]">
                  Action Required
                </span>
              </div>
              <form onSubmit={handleManualCorrection} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="corr-vendor" className="mb-1 block text-xs font-semibold text-[#374151]">
                    Vendor Name
                  </label>
                  <input
                    id="corr-vendor"
                    value={corrVendor}
                    onChange={(e) => setCorrVendor(e.target.value)}
                    className="input-clean"
                  />
                </div>
                <div>
                  <label htmlFor="corr-inv" className="mb-1 block text-xs font-semibold text-[#374151]">
                    Receipt Number
                  </label>
                  <input
                    id="corr-inv"
                    value={corrInvoiceNo}
                    onChange={(e) => setCorrInvoiceNo(e.target.value)}
                    className="input-clean"
                  />
                </div>
                <div>
                  <label htmlFor="corr-date" className="mb-1 block text-xs font-semibold text-[#374151]">
                    Receipt Date
                  </label>
                  <input
                    id="corr-date"
                    type="date"
                    value={corrDate}
                    onChange={(e) => setCorrDate(e.target.value)}
                    className="input-clean"
                  />
                </div>
                <div>
                  <label htmlFor="corr-total" className="mb-1 block text-xs font-semibold text-[#374151]">
                    Total Amount
                  </label>
                  <input
                    id="corr-total"
                    type="number"
                    step="0.01"
                    value={corrTotal}
                    onChange={(e) => setCorrTotal(e.target.value)}
                    className="input-clean mono"
                  />
                </div>
                <div className="col-span-full">
                  <label htmlFor="corr-notes" className="mb-1 block text-xs font-semibold text-[#374151]">
                    Notes
                  </label>
                  <input
                    id="corr-notes"
                    value={corrNotes}
                    onChange={(e) => setCorrNotes(e.target.value)}
                    placeholder="Add context for your finance team"
                    className="input-clean"
                  />
                </div>
                <div className="col-span-full">
                  <button type="submit" className="btn-accent" disabled={busy}>
                    Save &amp; Resubmit for Check
                  </button>
                </div>
              </form>
            </div>
          )}

          <ClaimDetailPanel
            claim={selectedDetail}
            findings={findings}
            decisions={decisions}
            onDownloadDocument={handleDownload}
          />
        </div>
      )}
    </div>
  );
}
