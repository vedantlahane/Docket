import { Link, useNavigate } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { DocketApiError } from "@/api/client";
import type { ClaimStatus, ReviewQueueItem, RiskLevel } from "@/api/schemas";
import {
  useBatchApproveMutation,
  useCompliantFastLaneQuery,
  useQueueInfiniteQuery,
} from "@/features/queue/useQueue";
import { usePendingUndoStore } from "@/lib/pending-undo";
import { Amount } from "@/ui/Amount";
import { Button } from "@/ui/Button";
import { Dot, type DotTone } from "@/ui/Dot";
import { Empty } from "@/ui/Empty";
import { ErrorState } from "@/ui/ErrorState";
import { Input } from "@/ui/Input";
import { Kbd } from "@/ui/Kbd";
import { MockMarker } from "@/ui/MockMarker";
import { PageTitle } from "@/ui/PageTitle";
import { Row } from "@/ui/Row";
import { Skeleton, useDelayedLoading } from "@/ui/Skeleton";
import { TextLink } from "@/ui/TextLink";

const LazyQueueFilterSheet = lazy(() =>
  import("@/features/queue/QueueFilterSheet").then((mod) => ({ default: mod.QueueFilterSheet })),
);
const LazyFastLaneApproveDialog = lazy(() =>
  import("@/features/queue/FastLaneApproveDialog").then((mod) => ({
    default: mod.FastLaneApproveDialog,
  })),
);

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
  const [filterActivated, setFilterActivated] = useState(false);
  const [fastLaneExpanded, setFastLaneExpanded] = useState(false);
  const [confirmBatchOpen, setConfirmBatchOpen] = useState(false);
  const [confirmActivated, setConfirmActivated] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [deselectedFastLaneIds, setDeselectedFastLaneIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    if (filterOpen) setFilterActivated(true);
  }, [filterOpen]);

  useEffect(() => {
    if (fastLaneExpanded) {
      void import("@/features/queue/FastLaneApproveDialog");
    }
  }, [fastLaneExpanded]);

  useEffect(() => {
    if (confirmBatchOpen) setConfirmActivated(true);
  }, [confirmBatchOpen]);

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

  const normalizedSearch = searchQuery.trim().toLowerCase();

  const flaggedItems = useMemo(() => {
    const base =
      statusFilter === "compliant"
        ? allLoadedItems
        : allLoadedItems.filter(
            (item) => item.status !== "compliant" && item.id !== pendingUndo?.claimId,
          );
    return base.filter((item) => {
      if (riskFilter && item.riskLevel !== riskFilter) {
        return false;
      }
      if (!normalizedSearch) {
        return true;
      }
      const haystack =
        `${item.vendorName ?? ""} ${item.claimNumber} ${item.verdict} ${item.totalAmount}`.toLowerCase();
      return haystack.includes(normalizedSearch);
    });
  }, [allLoadedItems, normalizedSearch, pendingUndo?.claimId, riskFilter, statusFilter]);

  const totalQueueRows = queueQuery.data?.pages[0]?.total ?? 0;
  const compliantCount = statusFilter || riskFilter ? 0 : (compliantQuery.data?.total ?? 0);
  const waitingCount =
    normalizedSearch || riskFilter
      ? flaggedItems.length
      : statusFilter === "compliant"
        ? totalQueueRows
        : Math.max(0, totalQueueRows - compliantCount - (pendingUndo ? 1 : 0));

  const showFilterTrigger = true;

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

  const selectedCompliantItems = useMemo(
    () => compliantItems.filter((item) => !deselectedFastLaneIds.has(item.id)),
    [compliantItems, deselectedFastLaneIds],
  );

  const toggleFastLaneItem = (id: string) => {
    setDeselectedFastLaneIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const totalCompliantAmount = useMemo(
    () => selectedCompliantItems.reduce((sum, item) => sum + item.totalAmount, 0),
    [selectedCompliantItems],
  );

  const compliantCurrencyBreakdown = useMemo(() => {
    const byCurrency = new Map<string, number>();
    for (const item of selectedCompliantItems) {
      byCurrency.set(item.currency, (byCurrency.get(item.currency) ?? 0) + item.totalAmount);
    }
    return Array.from(byCurrency.entries()).map(([currency, amount]) => ({
      currency,
      amount,
    }));
  }, [selectedCompliantItems]);

  const updateFilters = (next: { status?: ClaimStatus; risk?: RiskLevel }) => {
    void navigate({
      to: "/queue",
      search: {
        status: next.status,
        risk: next.risk,
      },
    });
  };

  if (queueQuery.isError && !queueQuery.data) {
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

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-4">
          <p className="font-mono text-meta text-ink-2">
            Ordered by priority · <Kbd>J</Kbd> <Kbd>K</Kbd> move · <Kbd>Enter</Kbd> open
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Input
              type="search"
              aria-label="Search queue"
              placeholder="Search vendor or claim #"
              value={searchQuery}
              onChange={(event) => {
                setSearchQuery(event.target.value);
                setSelectedIndex(0);
              }}
              className="min-h-11 w-56"
            />
            {showFilterTrigger ? (
              <Button variant="outline" size="compact" onClick={() => setFilterOpen(true)}>
                Filter
                {statusFilter || riskFilter ? " (active)" : ""}
              </Button>
            ) : null}
          </div>
        </div>

        {statusFilter || riskFilter || normalizedSearch ? (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            {statusFilter ? (
              <Button
                type="button"
                variant="outline"
                size="compact"
                className="min-h-9 px-2.5 font-mono text-meta"
                onClick={() => updateFilters({ status: undefined, risk: riskFilter })}
              >
                Status: {statusFilter.replaceAll("_", " ")} ×
              </Button>
            ) : null}
            {riskFilter ? (
              <Button
                type="button"
                variant="outline"
                size="compact"
                className="min-h-9 px-2.5 font-mono text-meta"
                onClick={() => updateFilters({ status: statusFilter, risk: undefined })}
              >
                Risk: {riskFilter} ×
              </Button>
            ) : null}
            {normalizedSearch ? (
              <Button
                type="button"
                variant="outline"
                size="compact"
                className="min-h-9 px-2.5 font-mono text-meta"
                onClick={() => setSearchQuery("")}
              >
                Search: {searchQuery.trim()} ×
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      {queueQuery.isError && queueQuery.data ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-4 border border-line bg-paper-2 px-4 py-3 text-body text-ink"
        >
          <span>
            Showing cached queue data. Could not refresh latest claims.
            {queueQuery.error instanceof DocketApiError && queueQuery.error.requestId ? (
              <span className="ml-2 font-mono text-meta text-ink-2">
                {queueQuery.error.requestId}
              </span>
            ) : null}
          </span>
          <Button variant="outline" size="compact" onClick={() => void queueQuery.refetch()}>
            Retry
          </Button>
        </div>
      ) : null}

      {showSkeleton ? (
        <div className="border-t border-line">
          <Row loading />
          <Row loading />
          <Row loading />
          <Row loading />
        </div>
      ) : flaggedItems.length === 0 &&
        (compliantItems.length === 0 || Boolean(normalizedSearch)) ? (
        <Empty
          message="Nothing waiting."
          detail={
            statusFilter || riskFilter || normalizedSearch
              ? "No claims match the active filters."
              : "All submitted claims have been reviewed."
          }
          action={
            statusFilter || riskFilter || normalizedSearch ? (
              <div className="flex flex-wrap items-center gap-3">
                <Button
                  variant="outline"
                  onClick={() => {
                    setSearchQuery("");
                    updateFilters({});
                  }}
                >
                  Clear filters
                </Button>
                {queueQuery.hasNextPage ? (
                  <Button
                    variant="text"
                    disabled={queueQuery.isFetchingNextPage}
                    onClick={() => void queueQuery.fetchNextPage()}
                  >
                    Load more items
                  </Button>
                ) : null}
              </div>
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
            <div className="space-y-4 border border-line bg-paper-2/50 p-5">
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
                    <Button
                      variant="primary"
                      disabled={selectedCompliantItems.length === 0}
                      onClick={() => setConfirmBatchOpen(true)}
                    >
                      {selectedCompliantItems.length === compliantItems.length
                        ? `Approve all ${compliantItems.length}`
                        : `Approve ${selectedCompliantItems.length} selected`}
                    </Button>
                  </div>
                ) : null}
              </div>

              {fastLaneExpanded ? (
                <div className="border-t border-line">
                  {compliantItems.map((item) => {
                    const checked = !deselectedFastLaneIds.has(item.id);
                    return (
                      <Row key={item.id} interactive className="px-2">
                        <div className="flex min-h-11 items-center gap-3">
                          <input
                            type="checkbox"
                            aria-label={`Select ${item.claimNumber}`}
                            checked={checked}
                            onChange={() => toggleFastLaneItem(item.id)}
                            className="h-4 w-4 accent-ink"
                          />
                          <Link
                            to="/claims/$claimId"
                            params={{ claimId: item.id }}
                            className="flex min-h-11 flex-1 flex-col gap-2 py-1 sm:flex-row sm:items-center sm:justify-between focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                          >
                            <div className="flex flex-wrap items-center gap-4">
                              <Dot tone="low" label="Low" />
                              <span>{item.vendorName ?? "Unknown vendor"}</span>
                              <span className="font-mono text-meta text-ink-2">
                                {item.claimNumber}
                              </span>
                            </div>
                            <Amount value={item.totalAmount} currency={item.currency} />
                          </Link>
                        </div>
                      </Row>
                    );
                  })}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      )}

      {queueQuery.isFetching && !showSkeleton ? (
        <Skeleton className="h-px w-full" label="Refreshing queue" />
      ) : null}

      {filterActivated || filterOpen ? (
        <Suspense fallback={null}>
          <LazyQueueFilterSheet
            open={filterOpen}
            onOpenChange={setFilterOpen}
            statusFilter={statusFilter}
            riskFilter={riskFilter}
            onUpdateFilters={updateFilters}
          />
        </Suspense>
      ) : null}

      {confirmActivated || confirmBatchOpen ? (
        <Suspense fallback={null}>
          <LazyFastLaneApproveDialog
            open={confirmBatchOpen}
            onOpenChange={setConfirmBatchOpen}
            count={selectedCompliantItems.length}
            totalAmount={totalCompliantAmount}
            currencyBreakdown={compliantCurrencyBreakdown}
            isPending={batchApproveMutation.isPending}
            errorMessage={
              batchApproveMutation.isError
                ? batchApproveMutation.error instanceof Error
                  ? batchApproveMutation.error.message
                  : "Batch approval failed."
                : undefined
            }
            onConfirm={async () => {
              try {
                await batchApproveMutation.mutateAsync({
                  claimIds: selectedCompliantItems.map((item) => item.id),
                });
                setDeselectedFastLaneIds(new Set());
                setConfirmBatchOpen(false);
                setFastLaneExpanded(false);
              } catch {
                // Inline alert inside dialog displays batchApproveMutation.error
              }
            }}
          />
        </Suspense>
      ) : null}
    </section>
  );
}
