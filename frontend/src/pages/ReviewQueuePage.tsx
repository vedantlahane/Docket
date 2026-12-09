import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiError, docketApi } from "../api/client";
import { ClaimDetailPanel } from "../components/ClaimDetailPanel";
import { EmptyStateGraphic } from "../components/Graphics";
import { MotionCard, StaggerGrid } from "../components/MotionPrimitives";
import { ClaimStatusBadge, RiskBadge } from "../components/StatusBadge";
import { useAuth } from "../context/AuthContext";
import type {
  AgentFindingOut,
  AuditEventOut,
  ClaimDetailOut,
  ClaimStatus,
  ClaimSummaryOut,
  ReviewAction,
  ReviewDecisionOut,
} from "../types/api";

const REVIEW_FILTER_OPTIONS: Array<{ value: ClaimStatus | ""; label: string }> = [
  { value: "", label: "All Pending Review" },
  { value: "needs_manual_correction", label: "Needs Details" },
  { value: "compliant", label: "Ready to Approve" },
  { value: "needs_information", label: "Info Requested" },
  { value: "non_compliant", label: "Policy Flag" },
  { value: "escalated", label: "Escalated" },
];

const EVENT_LABELS: Record<string, string> = {
  "claim.created": "Expense submitted",
  "claim.queued": "Added to check queue",
  "claim.processing_started": "Policy check started",
  "claim.quality_gate_failed": "Missing receipt details detected",
  "claim.routed_to_review": "Policy check completed",
  "workflow.completed": "Verification finished",
  "review.decision_recorded": "Finance decision saved",
  "claim.manual_correction": "Details updated by user",
  "claim.requeued": "Re-submitted for check",
  "claim.document_uploaded": "Receipt attached",
};

function formatActivityDetail(ev: AuditEventOut): string {
  const payload = ev.payload || {};
  if (typeof payload.status === "string") {
    return `Status: ${payload.status.replace(/_/g, " ")}`;
  }
  if (typeof payload.action === "string") {
    return `Action: ${payload.action.replace(/_/g, " ")}`;
  }
  if (typeof payload.filename === "string") {
    return `File: ${payload.filename}`;
  }
  if (typeof payload.total_amount === "string") {
    return `Total: ${payload.total_amount} ${String(payload.currency || "USD")}`;
  }
  return new Date(ev.created_at).toLocaleString();
}

export function ReviewQueuePage() {
  const { token } = useAuth();
  const [queueItems, setQueueItems] = useState<ClaimSummaryOut[]>([]);
  const [statusFilter, setStatusFilter] = useState<ClaimStatus | "">("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ClaimDetailOut | null>(null);
  const [findings, setFindings] = useState<AgentFindingOut[]>([]);
  const [decisions, setDecisions] = useState<ReviewDecisionOut[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventOut[]>([]);
  const [reviewNotes, setReviewNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    if (!token) return;
    try {
      const [queueRes, eventsRes] = await Promise.all([
        docketApi.listReviewQueue(token, statusFilter),
        docketApi.listAuditEvents(token, { limit: 25 }),
      ]);
      setQueueItems(Array.isArray(queueRes.items) ? queueRes.items : []);
      setAuditEvents(Array.isArray(eventsRes) ? eventsRes : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load review queue.");
    }
  }, [token, statusFilter]);

  const loadClaimContext = useCallback(
    async (claimId: string) => {
      if (!token) return;
      try {
        const [claimRes, findingsRes, decisionsRes, claimEvents] = await Promise.all([
          docketApi.getClaim(token, claimId),
          docketApi.getClaimFindings(token, claimId),
          docketApi.listClaimDecisions(token, claimId),
          docketApi.listAuditEvents(token, { claim_id: claimId, limit: 30 }),
        ]);
        setDetail(claimRes);
        setFindings(Array.isArray(findingsRes) ? findingsRes : []);
        setDecisions(Array.isArray(decisionsRes) ? decisionsRes : []);
        setAuditEvents(Array.isArray(claimEvents) ? claimEvents : []);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load expense details.");
      }
    },
    [token]
  );

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  useEffect(() => {
    if (selectedId) {
      void loadClaimContext(selectedId);
    }
  }, [selectedId, loadClaimContext]);

  async function handleDrainWorker() {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await docketApi.drainClaimWorker(token);
      setNotice(`Checked ${res.processed_count} pending expense(s).`);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to check pending expenses.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDecision(action: Exclude<ReviewAction, "manual_correction">) {
    if (!token || !detail) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const dec = await docketApi.submitReviewDecision(token, detail.id, {
        action,
        notes: reviewNotes.trim() || null,
      });
      setNotice(
        `Decision saved (${dec.action.replace(/_/g, " ")}) on ${detail.claim_number}.`
      );
      setReviewNotes("");
      await loadQueue();
      await loadClaimContext(detail.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save decision.");
    } finally {
      setBusy(false);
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

  const highRiskCount = queueItems.filter(
    (c) => c.risk_level === "high" || c.risk_level === "critical"
  ).length;
  const violationCount = queueItems.filter((c) => c.status === "non_compliant").length;
  const escalatedCount = queueItems.filter((c) => c.status === "escalated").length;
  const isTerminal = detail?.status === "approved" || detail?.status === "rejected";

  return (
    <div className="flex flex-col gap-5">
      <StaggerGrid className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Pending Review</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {queueItems.length}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Awaiting decision</div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">High Risk</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {highRiskCount}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Priority review</div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Policy Flags</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {violationCount}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Over limit or mismatched</div>
        </MotionCard>

        <MotionCard className="border-[#059669]/25 bg-[#059669]/4 p-4">
          <div className="text-xs font-medium text-[#047857]">Escalated</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#059669]">
            {escalatedCount}
          </div>
          <div className="mt-1 text-[11px] text-[#047857]">Duplicates or exceptions</div>
        </MotionCard>
      </StaggerGrid>

      <div className="card-flat flex flex-wrap items-center justify-between gap-3 rounded-xl p-4">
        <div>
          <h2 className="text-sm font-bold text-[#111418]">Review Queue</h2>
          <p className="text-xs text-[#6B7280]">
            Filter expenses by status or run checks on newly submitted receipts.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Filter queue by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as ClaimStatus | "")}
            className="input-clean w-auto min-w-[200px]"
          >
            {REVIEW_FILTER_OPTIONS.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn-accent"
            disabled={busy}
            onClick={() => void handleDrainWorker()}
          >
            Process Pending Expenses
          </button>
        </div>
      </div>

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

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[350px_minmax(0,1fr)]">
        <div className="card-flat rounded-xl p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-bold text-[#111418]">
              Expenses ({queueItems.length})
            </h3>
            <button
              type="button"
              className="btn-outline py-1 text-xs"
              onClick={() => void loadQueue()}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </button>
          </div>

          {queueItems.length === 0 ? (
            <EmptyStateGraphic message="All caught up — no expenses waiting for review." />
          ) : (
            <div className="flex flex-col gap-2">
              {queueItems.map((item) => {
                const isSelected = selectedId === item.id;
                const isHigh = item.risk_level === "high" || item.risk_level === "critical";
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedId(item.id)}
                    className={`w-full rounded-lg border border-l-4 p-3 text-left transition-colors ${
                      isSelected
                        ? "border-[#059669] border-l-[#059669] bg-[#059669]/6"
                        : isHigh
                          ? "border-[#E5E7EB] border-l-[#111418] bg-[#FFFFFF] hover:bg-[#F8F9FB]"
                          : "border-[#E5E7EB] border-l-[#059669]/55 bg-[#FFFFFF] hover:bg-[#F8F9FB]"
                    }`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <strong className="mono text-xs text-[#111418]">
                        {item.claim_number}
                      </strong>
                      <strong className="num mono text-xs text-[#111418]">
                        {item.total_amount} {item.currency}
                      </strong>
                    </div>
                    <div className="mb-2 text-xs text-[#6B7280]">
                      {item.vendor_name || "Vendor N/A"} ·{" "}
                      <span className="capitalize">{item.category.replace(/_/g, " ")}</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <ClaimStatusBadge status={item.status} />
                      <RiskBadge risk={item.risk_level} />
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex flex-col gap-5">
          {!detail ? (
            <div className="card-flat rounded-xl p-6">
              <EmptyStateGraphic message="Select an expense from the list to inspect its receipt, policy checks, and approval actions." />
            </div>
          ) : (
            <>
              <div className="card-flat rounded-xl p-5">
                <div className="mb-3 flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-bold text-[#111418]">Finance Decision</h3>
                    <p className="text-xs text-[#6B7280]">
                      Approve payout, decline, or request additional receipt details.
                    </p>
                  </div>
                  {isTerminal && (
                    <span className="rounded-md bg-[#059669]/10 px-2.5 py-0.5 text-[11px] font-semibold text-[#047857]">
                      Finalized
                    </span>
                  )}
                </div>
                <div className="mb-3">
                  <label
                    htmlFor="reviewer-notes"
                    className="mb-1 block text-xs font-semibold text-[#374151]"
                  >
                    Decision Notes
                  </label>
                  <textarea
                    id="reviewer-notes"
                    rows={2}
                    disabled={isTerminal}
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                    placeholder="Add reason or instructions for the employee..."
                    className="input-clean"
                  />
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="btn-accent"
                    disabled={busy || isTerminal}
                    onClick={() => void handleDecision("approve")}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="btn-ink"
                    disabled={busy || isTerminal}
                    onClick={() => void handleDecision("reject")}
                  >
                    Decline
                  </button>
                  <button
                    type="button"
                    className="btn-outline"
                    disabled={busy || isTerminal}
                    onClick={() => void handleDecision("request_clarification")}
                  >
                    Ask for Details
                  </button>
                  <button
                    type="button"
                    className="btn-outline"
                    disabled={busy || isTerminal}
                    onClick={() => void handleDecision("escalate")}
                  >
                    Escalate
                  </button>
                </div>
              </div>

              <ClaimDetailPanel
                claim={detail}
                findings={findings}
                decisions={decisions}
                onDownloadDocument={handleDownload}
              />
            </>
          )}

          <div className="card-flat rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-[#111418]">
                  Activity Log {detail ? `· ${detail.claim_number}` : ""}
                </h3>
                <p className="text-xs text-[#6B7280]">
                  Complete timeline of submissions, policy checks, and reviewer actions.
                </p>
              </div>
              <span className="rounded-md bg-[#F1F3F6] px-2 py-0.5 text-xs font-medium text-[#374151]">
                {auditEvents.length} events
              </span>
            </div>

            {auditEvents.length === 0 ? (
              <EmptyStateGraphic message="No activity recorded yet." />
            ) : (
              <div className="flex flex-col gap-2">
                {auditEvents.slice(0, 10).map((ev) => (
                  <div
                    key={ev.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] px-3.5 py-2.5 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-[#111418]">
                        {EVENT_LABELS[ev.event_type] || ev.event_type.replace(/[._]/g, " ")}
                      </span>
                      <span className="ml-2 text-[#6B7280]">
                        {formatActivityDetail(ev)}
                      </span>
                    </div>
                    <span className="rounded bg-[#FFFFFF] px-2 py-0.5 text-[11px] capitalize text-[#6B7280]">
                      {ev.actor_type === "user" ? "Team Member" : "Automated"}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
