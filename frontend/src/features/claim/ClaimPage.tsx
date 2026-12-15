import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { m } from "motion/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { DocketApiError, formatApiError } from "@/api/client";
import type {
  ClaimDetail,
  Finding,
  ReviewDecisionIn,
  ReviewQueueItem,
  RiskLevel,
} from "@/api/schemas";
import { ClaimSubnav } from "@/features/claim/ClaimSubnav";
import {
  useClaimDecisionsQuery,
  useClaimDetailQuery,
  useClaimFindingsQuery,
  useProcessClaimMutation,
  useReplyClarificationMutation,
  useSubmitDecisionMutation,
} from "@/features/claim/useClaim";
import { getHomeRouteForRole, hasAnyRole, useAuthStore } from "@/lib/auth";
import { formatAmount, formatConfidence, formatShortDate, formatTimestamp } from "@/lib/format";
import { usePendingUndoStore } from "@/lib/pending-undo";
import { Amount } from "@/ui/Amount";
import { Button } from "@/ui/Button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/ui/Dialog";
import { Dot, type DotTone } from "@/ui/Dot";
import { ErrorState } from "@/ui/ErrorState";
import { Field } from "@/ui/Field";
import { Hairline } from "@/ui/Hairline";
import { Kbd } from "@/ui/Kbd";
import { MockMarker } from "@/ui/MockMarker";
import { Skeleton, useDelayedLoading } from "@/ui/Skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/ui/Table";
import { Textarea } from "@/ui/Textarea";
import { TextLink } from "@/ui/TextLink";

type DecisionAction = ReviewDecisionIn["action"];

const reasonFormSchema = z.object({
  notes: z.string().trim().min(3, "Enter a reason (at least 3 characters).").max(2000),
});

type ReasonFormValues = z.infer<typeof reasonFormSchema>;

const ACTION_LABELS: Record<
  DecisionAction,
  { button: string; past: string; dialogTitle: string; dialogDescription: string }
> = {
  approve: {
    button: "Approve",
    past: "Approved",
    dialogTitle: "Approve flagged claim",
    dialogDescription: "State why this claim should be approved despite active findings.",
  },
  reject: {
    button: "Reject",
    past: "Rejected",
    dialogTitle: "Reject claim",
    dialogDescription: "State the policy or validation violation for the audit log.",
  },
  escalate: {
    button: "Escalate",
    past: "Escalated",
    dialogTitle: "Escalate claim",
    dialogDescription: "Explain why this requires senior Finance Admin review.",
  },
  request_clarification: {
    button: "Ask for clarification",
    past: "Clarification requested",
    dialogTitle: "Ask employee for clarification",
    dialogDescription: "This question will be sent to the employee's Inbox.",
  },
};

function riskDot(riskLevel: RiskLevel | null): { tone: DotTone; label: string } | null {
  if (!riskLevel) return null;
  if (riskLevel === "critical") return { tone: "high", label: "Critical" };
  if (riskLevel === "high") return { tone: "high", label: "High" };
  if (riskLevel === "medium") return { tone: "medium", label: "Medium" };
  return { tone: "low", label: "Low" };
}

function deriveSummary(claim: ClaimDetail, findings: Finding[]): string {
  if (claim.aiSummary) {
    return claim.aiSummary;
  }
  const synthesis = findings.find((f) => f.agentType === "synthesis");
  if (synthesis) {
    return synthesis.explanation;
  }
  const flagged = findings.find((f) => f.severity !== "info");
  if (flagged) {
    return `${flagged.title}. ${flagged.explanation}`;
  }
  return "Checks completed. Ready for reviewer decision.";
}

function deriveRecommendedAction(claim: ClaimDetail): DecisionAction {
  if (claim.recommendedAction) {
    return claim.recommendedAction;
  }
  if (claim.status === "escalated") return "escalate";
  if (claim.status === "non_compliant") return "reject";
  if (claim.status === "needs_information" || claim.status === "needs_manual_correction") {
    return "request_clarification";
  }
  return "approve";
}

const DECISION_ACTION_PAST: Record<string, string> = {
  approve: "Approved",
  reject: "Rejected",
  escalate: "Escalated",
  request_clarification: "Clarification requested",
  manual_correction: "Manual correction",
};

export function ClaimPage({ claimId }: { claimId: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((state) => state.user);
  const canReview = hasAnyRole(user, ["reviewer", "admin"]);

  const claimQuery = useClaimDetailQuery(claimId);
  const findingsQuery = useClaimFindingsQuery(claimId);
  const decisionsQuery = useClaimDecisionsQuery(claimId);
  const submitDecision = useSubmitDecisionMutation(claimId);
  const processClaim = useProcessClaimMutation(claimId);
  const replyClarification = useReplyClarificationMutation(claimId);

  const pendingUndo = usePendingUndoStore((state) => state.pending);
  const scheduleUndo = usePendingUndoStore((state) => state.schedule);

  const [reasonAction, setReasonAction] = useState<DecisionAction | null>(null);
  const [clarificationReply, setClarificationReply] = useState("");
  const showSkeleton = useDelayedLoading(claimQuery.isLoading, 250);

  const reasonForm = useForm<ReasonFormValues>({
    resolver: zodResolver(reasonFormSchema),
    defaultValues: { notes: "" },
  });

  const claim = claimQuery.data;
  const findings = findingsQuery.data ?? [];
  const decisions = decisionsQuery.data ?? [];

  const adjacentQueueIds = useMemo(() => {
    const cached = queryClient.getQueriesData<{
      pages?: Array<{ items?: ReviewQueueItem[] }>;
    }>({ queryKey: ["reviews", "queue"] });
    for (const [, data] of cached) {
      const items = data?.pages?.flatMap((page) => page.items ?? []) ?? [];
      const index = items.findIndex((item) => item.id === claimId);
      if (index !== -1) {
        return {
          prevId: index > 0 ? (items[index - 1]?.id ?? null) : null,
          nextId: index < items.length - 1 ? (items[index + 1]?.id ?? null) : null,
        };
      }
    }
    return { prevId: null, nextId: null };
  }, [claimId, queryClient]);

  const approveBlockedReason = useMemo(() => {
    if (!claim) return null;
    if (claim.status === "needs_manual_correction") {
      return "Resolve extracted fields before approving.";
    }
    if (claim.status === "escalated" && user?.role !== "admin") {
      return "Escalated claims require administrator approval.";
    }
    return null;
  }, [claim, user?.role]);

  const clarificationBlocked = claim?.status === "clarification_requested";

  const isFlagged = useMemo(() => {
    if (!claim) return false;
    if (claim.status !== "compliant") return true;
    return findings.some((f) => f.severity !== "info");
  }, [claim, findings]);

  const isTerminal = claim?.status === "approved" || claim?.status === "rejected";
  const isPendingForThisClaim = pendingUndo?.claimId === claimId;

  const scheduleAction = useCallback(
    (action: DecisionAction, notes?: string) => {
      if (!claim) return;
      scheduleUndo(
        {
          claimId: claim.id,
          claimNumber: claim.claimNumber,
          action,
          notes,
          label: ACTION_LABELS[action].past,
          commit: async () => {
            await submitDecision.mutateAsync({ action, notes });
          },
        },
        5,
      );
    },
    [claim, scheduleUndo, submitDecision],
  );

  const triggerAction = useCallback(
    (action: DecisionAction) => {
      if (!canReview || !claim || isTerminal || isPendingForThisClaim) {
        return;
      }
      if (action === "approve" && approveBlockedReason) {
        return;
      }
      if (action === "request_clarification" && clarificationBlocked) {
        return;
      }
      const needsReason = action !== "approve" || isFlagged;
      if (needsReason) {
        reasonForm.reset({ notes: "" });
        setReasonAction(action);
        return;
      }
      scheduleAction("approve");
    },
    [
      approveBlockedReason,
      canReview,
      claim,
      clarificationBlocked,
      isFlagged,
      isPendingForThisClaim,
      isTerminal,
      reasonForm,
      scheduleAction,
    ],
  );

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (reasonAction !== null) {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }

      const key = event.key.toLowerCase();
      if (key === "escape") {
        event.preventDefault();
        const home = user ? getHomeRouteForRole(user.role) : "/queue";
        void navigate({ to: home });
        return;
      }

      if (!canReview || !claim || isTerminal || isPendingForThisClaim) {
        return;
      }

      if (key === "a") {
        event.preventDefault();
        triggerAction("approve");
      } else if (key === "r") {
        event.preventDefault();
        triggerAction("reject");
      } else if (key === "e") {
        event.preventDefault();
        triggerAction("escalate");
      } else if (key === "c") {
        event.preventDefault();
        triggerAction("request_clarification");
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    canReview,
    claim,
    isPendingForThisClaim,
    isTerminal,
    navigate,
    reasonAction,
    triggerAction,
    user,
  ]);

  const onConfirmReason = reasonForm.handleSubmit((values) => {
    if (!reasonAction) return;
    const action = reasonAction;
    setReasonAction(null);
    scheduleAction(action, values.notes);
  });

  if (claimQuery.isError && !claim) {
    const err = claimQuery.error;
    const cause = err instanceof Error ? err.message : "Could not load claim.";
    const requestId = err instanceof DocketApiError ? err.requestId : undefined;
    return (
      <section className="space-y-8">
        <TextLink asChild arrow="left">
          <Link to={user ? getHomeRouteForRole(user.role) : "/queue"}>Back</Link>
        </TextLink>
        <ErrorState
          message="Could not load this claim."
          cause={cause}
          requestId={requestId}
          onRetry={() => void claimQuery.refetch()}
        />
      </section>
    );
  }

  if (showSkeleton || !claim) {
    return (
      <section className="space-y-10">
        <h1 className="sr-only">Claim review</h1>
        <Skeleton className="h-12 w-80" />
        <Skeleton className="h-6 w-64" />
        <Skeleton className="h-8 w-full" />
        <div className="flex gap-4">
          <Skeleton className="h-11 w-28" />
          <Skeleton className="h-11 w-24" />
          <Skeleton className="h-11 w-24" />
        </div>
      </section>
    );
  }

  const risk = riskDot(claim.riskLevel);
  const recommended = deriveRecommendedAction(claim);
  const summaryText = deriveSummary(claim, findings);
  const confidence = claim.aiConfidence ?? claim.ocrConfidence;
  const staleError = claimQuery.isError
    ? claimQuery.error
    : findingsQuery.isError
      ? findingsQuery.error
      : null;

  return (
    <section className="space-y-12">
      {staleError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-4 border border-line bg-paper-2 px-4 py-3 text-body text-ink"
        >
          <span>
            Showing cached claim data. Could not refresh latest updates.
            {staleError instanceof DocketApiError && staleError.requestId ? (
              <span className="ml-2 font-mono text-meta text-ink-2">{staleError.requestId}</span>
            ) : null}
          </span>
          <Button
            variant="outline"
            size="compact"
            onClick={() => {
              void claimQuery.refetch();
              void findingsQuery.refetch();
            }}
          >
            Retry
          </Button>
        </div>
      ) : null}

      <div className="space-y-4">
        {adjacentQueueIds.prevId || adjacentQueueIds.nextId ? (
          <nav
            aria-label="Queue sequence"
            className="flex items-center justify-between gap-4 border-b border-line pb-3 font-mono text-meta text-ink-2"
          >
            {adjacentQueueIds.prevId ? (
              <TextLink asChild arrow="left">
                <Link to="/claims/$claimId" params={{ claimId: adjacentQueueIds.prevId }}>
                  Previous in queue
                </Link>
              </TextLink>
            ) : (
              <span />
            )}
            {adjacentQueueIds.nextId ? (
              <TextLink asChild arrow="right">
                <Link to="/claims/$claimId" params={{ claimId: adjacentQueueIds.nextId }}>
                  Next in queue
                </Link>
              </TextLink>
            ) : null}
          </nav>
        ) : null}

        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <h1 className="text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink sm:text-value">
            {claim.vendorName ?? "Unknown vendor"}
          </h1>
          <Amount value={claim.totalAmount} currency={claim.currency} size="value" />
        </div>

        <ClaimSubnav
          claimId={claimId}
          active="overview"
          showFixFields={claim.status === "needs_manual_correction"}
        />

        <div className="flex flex-wrap items-center gap-4 text-body text-ink-2">
          <span>
            <span className="font-mono text-meta">{claim.claimNumber}</span> · {claim.submitterName}{" "}
            · {formatShortDate(claim.invoiceDate ?? claim.createdAt)} · {claim.category}
            {claim.department ? ` · ${claim.department}` : ""}
            {claim.invoiceNumber ? ` · #${claim.invoiceNumber}` : ""}
          </span>
          {risk ? <Dot tone={risk.tone} label={risk.label} /> : null}
          <MockMarker feature="human_decision" />
        </div>

        {claim.subtotal !== null || claim.taxAmount !== null || claim.documents.length > 0 ? (
          <p className="font-mono text-meta text-ink-2 tabular-nums">
            {[
              claim.subtotal !== null
                ? `Subtotal ${formatAmount(claim.subtotal, claim.currency)}`
                : null,
              claim.taxAmount !== null
                ? `Tax ${formatAmount(claim.taxAmount, claim.currency)}`
                : null,
              claim.documents.length > 0
                ? `${claim.documents.length} ${claim.documents.length === 1 ? "document" : "documents"}`
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        ) : null}

        {claim.status === "clarification_requested" ? (
          <div className="space-y-4">
            <m.p
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.15, ease: "easeOut" }}
              className="text-body font-semibold text-ink"
            >
              Waiting on employee
            </m.p>
            {claim.clarificationQuestion ? (
              <p className="border-l-2 border-ink bg-paper-2/70 py-2 pr-3 pl-4 text-body text-ink">
                {claim.clarificationQuestion}
              </p>
            ) : null}
            {user && (user.id === claim.submitterId || user.role === "employee" || canReview) ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const message = clarificationReply.trim();
                  if (message.length < 3) return;
                  void replyClarification
                    .mutateAsync(message)
                    .then(() => setClarificationReply(""));
                }}
                className="space-y-3 border-t border-line pt-4"
              >
                <Field
                  id="claim-clarification-reply"
                  label="Reply to clarification"
                  error={
                    replyClarification.isError
                      ? formatApiError(replyClarification.error).message
                      : undefined
                  }
                >
                  <Textarea
                    id="claim-clarification-reply"
                    rows={2}
                    placeholder="Provide missing context or explanation."
                    value={clarificationReply}
                    onChange={(event) => setClarificationReply(event.target.value)}
                  />
                </Field>
                <Button
                  type="submit"
                  size="compact"
                  loading={replyClarification.isPending}
                  disabled={clarificationReply.trim().length < 3}
                >
                  Send reply
                </Button>
              </form>
            ) : null}
          </div>
        ) : claim.status === "submitted" ? (
          <div className="flex flex-wrap items-center justify-between gap-4 border border-line bg-paper-2/70 p-4">
            <div className="space-y-1">
              <p className="text-body font-semibold text-ink">Ready for automated audit</p>
              {processClaim.isError ? (
                <p role="alert" className="text-body text-risk-high">
                  {formatApiError(processClaim.error).message}
                </p>
              ) : null}
            </div>
            {user && (user.id === claim.submitterId || canReview) ? (
              <Button
                type="button"
                variant="primary"
                loading={processClaim.isPending}
                onClick={() => processClaim.mutate()}
              >
                Run audit
              </Button>
            ) : null}
          </div>
        ) : claim.status === "needs_manual_correction" ? (
          <div className="flex flex-wrap items-center justify-between gap-4 border border-line border-l-2 border-l-ink bg-paper-2/70 p-4">
            <p className="text-body text-ink">
              Extracted invoice fields need verification before audit completion.
            </p>
            <TextLink asChild arrow="right">
              <Link to="/claims/$claimId/fix-fields" params={{ claimId }}>
                Fix extracted fields
              </Link>
            </TextLink>
          </div>
        ) : isTerminal ? (
          <m.p
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.15, ease: "easeOut" }}
            className="text-body font-semibold text-ink"
          >
            {claim.status === "approved" ? "Approved" : "Rejected"}
          </m.p>
        ) : null}
      </div>

      <div className="space-y-4 border border-line bg-paper-2/60 p-6">
        <p className="text-lead text-ink">{summaryText}</p>
        {confidence !== null ? (
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <span className="font-mono text-meta text-ink-2">Model confidence</span>
            <div className="h-1.5 w-28 bg-line" aria-hidden="true">
              <div
                className="h-full bg-ink"
                style={{ width: `${Math.max(4, Math.min(100, Math.round(confidence * 100)))}%` }}
              />
            </div>
            <span className="font-mono text-meta font-semibold tabular-nums text-ink">
              {formatConfidence(confidence)}
            </span>
          </div>
        ) : null}
      </div>

      {canReview && !isTerminal ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            {(["approve", "reject", "escalate"] as const).map((action) => {
              const disabled =
                isPendingForThisClaim || (action === "approve" && Boolean(approveBlockedReason));
              const variant =
                recommended === action
                  ? "primary"
                  : action === "reject"
                    ? "destructive"
                    : "outline";
              return (
                <Button
                  key={action}
                  variant={variant}
                  disabled={disabled}
                  onClick={() => triggerAction(action)}
                >
                  <span>{ACTION_LABELS[action].button}</span>
                  <Kbd>{action === "approve" ? "A" : action === "reject" ? "R" : "E"}</Kbd>
                </Button>
              );
            })}

            <Button
              variant={recommended === "request_clarification" ? "primary" : "text"}
              size="compact"
              disabled={isPendingForThisClaim || clarificationBlocked}
              onClick={() => triggerAction("request_clarification")}
            >
              <span>Ask for clarification</span>
              <Kbd>C</Kbd>
            </Button>
          </div>
          {approveBlockedReason ? (
            <p className="font-mono text-meta text-ink-2">{approveBlockedReason}</p>
          ) : null}
        </div>
      ) : null}

      <Hairline />

      {claim.lineItems.length > 0 ? (
        <div className="space-y-4">
          <h2 className="text-body font-semibold text-ink">Line items</h2>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Description</TableHead>
                <TableHead className="text-right">Qty</TableHead>
                <TableHead className="text-right">Unit</TableHead>
                <TableHead className="text-right">Amount</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {claim.lineItems.map((item, idx) => (
                <TableRow key={item.id ?? `${item.description}-${idx}`}>
                  <TableCell>{item.description}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">
                    {item.quantity ?? "—"}
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums">
                    {item.unitPrice !== null ? formatAmount(item.unitPrice, claim.currency) : "—"}
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums">
                    {formatAmount(item.amount, claim.currency)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : null}

      {decisions.length > 0 ? (
        <div className="space-y-4">
          <h2 className="font-mono text-meta uppercase tracking-wider text-ink-2">
            Decision history
          </h2>
          <ul aria-label="Decision history" className="border-t border-line">
            {decisions.map((entry) => (
              <li key={entry.id} className="space-y-1 border-b border-line py-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-body font-semibold text-ink">
                    {DECISION_ACTION_PAST[entry.action] ?? entry.action}
                    {entry.reviewerName ? (
                      <span className="ml-2 font-normal text-ink-2">by {entry.reviewerName}</span>
                    ) : null}
                  </span>
                  <span className="font-mono text-meta tabular-nums text-ink-2">
                    {formatTimestamp(entry.createdAt)}
                  </span>
                </div>
                {entry.notes ? <p className="text-body text-ink-2">{entry.notes}</p> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <Dialog
        open={reasonAction !== null}
        onOpenChange={(open) => {
          if (!open) setReasonAction(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {reasonAction ? ACTION_LABELS[reasonAction].dialogTitle : "Reason"}
            </DialogTitle>
            <DialogDescription>
              {reasonAction ? ACTION_LABELS[reasonAction].dialogDescription : ""}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={onConfirmReason} className="space-y-4">
            <Field
              id="decision-reason"
              label="Reason"
              error={reasonForm.formState.errors.notes?.message}
              required
            >
              <Textarea
                id="decision-reason"
                placeholder="State the specific reason."
                hasError={Boolean(reasonForm.formState.errors.notes)}
                {...reasonForm.register("notes")}
              />
            </Field>
            <DialogFooter>
              <Button variant="text" onClick={() => setReasonAction(null)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary">
                {reasonAction ? ACTION_LABELS[reasonAction].button : "Confirm"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </section>
  );
}
