import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { DocketApiError } from "@/api/client";
import type { ClaimStatus, ReviewQueueItem, RiskLevel } from "@/api/schemas";
import {
  useBatchApproveMutation,
  useCompliantFastLaneQuery,
  useQueueInfiniteQuery,
} from "@/features/queue/useQueue";
import { formatAmount } from "@/lib/format";
import { usePendingUndoStore } from "@/lib/pending-undo";
import {
  Amount,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Dot,
  type DotTone,
  Empty,
  ErrorState,
  Field,
  Hairline,
  Kbd,
  MockMarker,
  PageTitle,
  Row,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

function riskToDot(riskLevel: RiskLevel | null): { tone: DotTone; label: string } {
  if (riskLevel === "critical") return { tone: "high", label: "Critical" };
  if (riskLevel === "high") return { tone: "high", label: "High" };
  if (riskLevel === "medium") return { tone: "medium", label: "Medium" };
  return { tone: "low", label: "Low" };
}

function compactVerdict(item: ReviewQueueItem): string {
  const text = (item.verdict || item.status.replaceAll("_", " ")).trim();
  const words = text.split(/\s+/);
  return words.slice(0, 3).join(" ");
}

export function QueuePage({
  statusFilter,
  riskFilter,
}: {
  statusFilter?: ClaimStatus;
  riskFilter?: RiskLevel;
}) {
  const navigate = useNavigate();
  const pendingUndo = usePendingUndoStore((state) => state.pending);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [filterOpen, setFilterOpen] = useState(false);
  const [fastLaneExpanded, setFastLaneExpanded] = useState(false);
  const [confirmBatchOpen, setConfirmBatchOpen] = useState(false);

  const queueQuery = useQueueInfiniteQuery({ status: statusFilter, risk: riskFilter });
  const compliantQuery = useCompliantFastLaneQuery(!statusFilter && !riskFilter);
  const batchApproveMutation = useBatchApproveMutation();

  const showSkeleton = useDelayedLoading(queueQuery.isLoading, 250);

  const allLoadedItems = useMemo(
    () => queueQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [queueQuery.data],
  );

  const compliantItems = useMemo(() => {
    const items = compliantQuery.data?.items ?? [];
    return items.filter((item) => item.claimNumber !== pendingUndo?.claimNumber);
  }, [compliantQuery.data, pendingUndo?.claimNumber]);

  const flaggedItems = useMemo(() => {
    if (statusFilter === "compliant") {
      return allLoadedItems;
    }
    return allLoadedItems.filter(
      (item) => item.status !== "compliant" && item.id !== pendingUndo?.claimId,
    );
  }, [allLoadedItems, pendingUndo?.claimId, statusFilter]);

  const totalQueueRows = queueQuery.data?.pages[0]?.total ?? 0;
  const compliantCount = statusFilter || riskFilter ? 0 : (compliantQuery.data?.total ?? 0);
  const waitingCount =
    statusFilter === "compliant"
      ? totalQueueRows
      : Math.max(0, totalQueueRows - compliantCount - (pendingUndo ? 1 : 0));

  const showFilterTrigger = totalQueueRows > 50 || Boolean(statusFilter || riskFilter);

  useEffect(() => {
    if (selectedIndex >= flaggedItems.length && flaggedItems.length > 0) {
      setSelectedIndex(flaggedItems.length - 1);
    }
  }, [flaggedItems.length, selectedIndex]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (filterOpen || confirmBatchOpen) {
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
      if (event.metaKey || event.ctrlKey || event.altKey || flaggedItems.length === 0) {
        return;
      }

      const key = event.key.toLowerCase();
      if (key === "j") {
        event.preventDefault();
        setSelectedIndex((prev) => Math.min(prev + 1, flaggedItems.length - 1));
      } else if (key === "k") {
        event.preventDefault();
        setSelectedIndex((prev) => Math.max(prev - 1, 0));
      } else if (key === "enter") {
        const selected = flaggedItems[selectedIndex];
        if (selected) {
          event.preventDefault();
          void navigate({ to: "/claims/$claimId", params: { claimId: selected.id } });
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmBatchOpen, filterOpen, flaggedItems, navigate, selectedIndex]);

  const totalCompliantAmount = useMemo(
    () => compliantItems.reduce((sum, item) => sum + item.totalAmount, 0),
    [compliantItems],
  );

  const updateFilters = (next: { status?: ClaimStatus; risk?: RiskLevel }) => {
    void navigate({
      to: "/queue",
      search: {
        status: next.status,
        risk: next.risk,
      },
    });
  };

  if (queueQuery.isError) {
    const err = queueQuery.error;
    const cause = err instanceof Error ? err.message : "Could not load the review queue.";
    const requestId = err instanceof DocketApiError ? err.requestId : undefined;
    return (
      <section className="space-y-8">
        <PageTitle title="What's waiting for me?" />
        <ErrorState
          message="Could not load the review queue."
          cause={cause}
          requestId={requestId}
          onRetry={() => void queueQuery.refetch()}
        />
      </section>
    );
  }

  return (
    <section className="space-y-12">
      <div className="space-y-4">
        <PageTitle
          heroNumber={showSkeleton ? undefined : waitingCount}
          heroLabel={showSkeleton ? undefined : "waiting"}
          title="What's waiting for me?"
          loading={showSkeleton}
          mockFeature="claim_list_detail"
        />

        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="font-mono text-meta text-ink-2">
            Sorted by risk, then age · <Kbd>J</Kbd> <Kbd>K</Kbd> move · <Kbd>Enter</Kbd> open
          </p>
          {showFilterTrigger ? (
            <Button variant="text" size="compact" onClick={() => setFilterOpen(true)}>
              Filter
              {statusFilter || riskFilter ? " (active)" : ""}
            </Button>
          ) : null}
        </div>
      </div>

      {showSkeleton ? (
        <div className="border-t border-line">
          <Row loading />
          <Row loading />
          <Row loading />
          <Row loading />
        </div>
      ) : flaggedItems.length === 0 && compliantItems.length === 0 ? (
        <Empty
          message="Nothing waiting."
          detail={
            statusFilter || riskFilter
              ? "No claims match the active filters."
              : "All submitted claims have been reviewed."
          }
          action={
            statusFilter || riskFilter ? (
              <Button variant="outline" onClick={() => updateFilters({})}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-8">
          {flaggedItems.length > 0 ? (
            <ul aria-label="Review queue" className="border-t border-line">
              {flaggedItems.map((item, idx) => {
                const risk = riskToDot(item.riskLevel);
                const isSelected = idx === selectedIndex;
                return (
                  <li key={item.id}>
                    <Row
                      interactive
                      selected={isSelected}
                      className="px-2"
                      onMouseEnter={() => setSelectedIndex(idx)}
                    >
                      <Link
                        to="/claims/$claimId"
                        params={{ claimId: item.id }}
                        onFocus={() => setSelectedIndex(idx)}
                        className="flex min-h-11 flex-col gap-2 py-1 sm:flex-row sm:items-center sm:justify-between focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                      >
                        <div className="flex flex-wrap items-center gap-4">
                          <Dot tone={risk.tone} label={risk.label} />
                          <span className="font-semibold text-ink">
                            {item.vendorName ?? "Unknown vendor"}
                          </span>
                          <span className="font-mono text-meta text-ink-2">{item.claimNumber}</span>
                          <span className="text-body text-ink-2">{compactVerdict(item)}</span>
                        </div>
                        <Amount
                          value={item.totalAmount}
                          currency={item.currency}
                          className="sm:text-right"
                        />
                      </Link>
                    </Row>
                  </li>
                );
              })}
            </ul>
          ) : (
            <Empty
              message="No flagged claims waiting."
              detail="Only compliant fast-lane claims remain below."
            />
          )}

          {queueQuery.hasNextPage ? (
            <div>
              <TextLink
                href="#load-more"
                loading={queueQuery.isFetchingNextPage}
                onClick={(event) => {
                  event.preventDefault();
                  void queueQuery.fetchNextPage();
                }}
              >
                Load more
              </TextLink>
            </div>
          ) : null}

          {!statusFilter && !riskFilter && compliantItems.length > 0 ? (
            <div className="space-y-4 pt-4">
              <Hairline />
              <div className="flex flex-wrap items-center justify-between gap-4">
                <button
                  type="button"
                  aria-expanded={fastLaneExpanded}
                  onClick={() => setFastLaneExpanded((open) => !open)}
                  className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-body font-semibold text-ink hover:underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                >
                  <span>Compliant ({compliantItems.length})</span>
                  <span className="font-mono text-meta font-normal text-ink-2">
                    {fastLaneExpanded ? "Hide" : "Show"}
                  </span>
                </button>

                {fastLaneExpanded ? (
                  <div className="flex items-center gap-3">
                    <MockMarker feature="fast_lane_batch" />
                    <Button variant="primary" onClick={() => setConfirmBatchOpen(true)}>
                      Approve all {compliantItems.length}
                    </Button>
                  </div>
                ) : null}
              </div>

              {fastLaneExpanded ? (
                <div className="border-t border-line">
                  {compliantItems.map((item) => (
                    <Row key={item.id} interactive className="px-2">
                      <Link
                        to="/claims/$claimId"
                        params={{ claimId: item.id }}
                        className="flex min-h-11 flex-col gap-2 py-1 sm:flex-row sm:items-center sm:justify-between focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                      >
                        <div className="flex flex-wrap items-center gap-4">
                          <Dot tone="low" label="Low" />
                          <span>{item.vendorName ?? "Unknown vendor"}</span>
                          <span className="font-mono text-meta text-ink-2">{item.claimNumber}</span>
                        </div>
                        <Amount value={item.totalAmount} currency={item.currency} />
                      </Link>
                    </Row>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      )}

      {queueQuery.isFetching && !showSkeleton ? (
        <Skeleton className="h-px w-full" label="Refreshing queue" />
      ) : null}

      <Sheet open={filterOpen} onOpenChange={setFilterOpen}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>Filter queue</SheetTitle>
            <SheetDescription>Filters persist in the page URL.</SheetDescription>
          </SheetHeader>
          <div className="space-y-6 pt-6">
            <Field id="queue-status-filter" label="Status">
              <Select
                value={statusFilter ?? "all"}
                onValueChange={(val) =>
                  updateFilters({
                    status: val === "all" ? undefined : (val as ClaimStatus),
                    risk: riskFilter,
                  })
                }
              >
                <SelectTrigger id="queue-status-filter">
                  <SelectValue placeholder="All waiting statuses" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All waiting statuses</SelectItem>
                  <SelectItem value="escalated">Escalated</SelectItem>
                  <SelectItem value="non_compliant">Non-compliant</SelectItem>
                  <SelectItem value="needs_information">Needs information</SelectItem>
                  <SelectItem value="needs_manual_correction">Needs manual correction</SelectItem>
                  <SelectItem value="compliant">Compliant</SelectItem>
                </SelectContent>
              </Select>
            </Field>

            <Field id="queue-risk-filter" label="Risk">
              <Select
                value={riskFilter ?? "all"}
                onValueChange={(val) =>
                  updateFilters({
                    status: statusFilter,
                    risk: val === "all" ? undefined : (val as RiskLevel),
                  })
                }
              >
                <SelectTrigger id="queue-risk-filter">
                  <SelectValue placeholder="All risk levels" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All risk levels</SelectItem>
                  <SelectItem value="critical">Critical</SelectItem>
                  <SelectItem value="high">High</SelectItem>
                  <SelectItem value="medium">Medium</SelectItem>
                  <SelectItem value="low">Low</SelectItem>
                </SelectContent>
              </Select>
            </Field>

            <div className="flex items-center gap-4 pt-4">
              <Button
                variant="outline"
                onClick={() => {
                  updateFilters({});
                  setFilterOpen(false);
                }}
              >
                Clear filters
              </Button>
              <Button variant="primary" onClick={() => setFilterOpen(false)}>
                Done
              </Button>
            </div>
          </div>
        </SheetContent>
      </Sheet>

      <Dialog open={confirmBatchOpen} onOpenChange={setConfirmBatchOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Approve {compliantItems.length} compliant claims</DialogTitle>
            <DialogDescription>
              Total amount:{" "}
              <span className="font-mono tabular-nums text-ink">
                {formatAmount(totalCompliantAmount, "INR")}
              </span>
              . All {compliantItems.length} claims passed deterministic validation, duplicate, and
              policy checks.
            </DialogDescription>
          </DialogHeader>
          {batchApproveMutation.isError ? (
            <p role="alert" className="text-body text-ink">
              {batchApproveMutation.error instanceof Error
                ? batchApproveMutation.error.message
                : "Batch approval failed."}
            </p>
          ) : null}
          <DialogFooter>
            <Button variant="text" onClick={() => setConfirmBatchOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              loading={batchApproveMutation.isPending}
              onClick={async () => {
                await batchApproveMutation.mutateAsync({
                  claimIds: compliantItems.map((item) => item.id),
                });
                setConfirmBatchOpen(false);
                setFastLaneExpanded(false);
              }}
            >
              Approve all {compliantItems.length}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
