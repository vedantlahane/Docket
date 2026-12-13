import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { docketPorts } from "@/api";
import { DocketApiError } from "@/api/client";
import type { ClaimStatus, ClaimSummary, RiskLevel } from "@/api/schemas";
import { EXPENSE_CATEGORIES } from "@/features/submit/useSubmit";
import { useAuthStore } from "@/lib/auth";
import { formatShortDate } from "@/lib/format";
import {
  Amount,
  Button,
  Dot,
  type DotTone,
  Empty,
  ErrorState,
  Input,
  PageTitle,
  Row,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

const CLAIM_STATUS_OPTIONS: ReadonlyArray<{ value: ClaimStatus; label: string }> = [
  { value: "submitted", label: "Submitted" },
  { value: "processing", label: "Processing" },
  { value: "needs_manual_correction", label: "Needs field fix" },
  { value: "compliant", label: "Compliant" },
  { value: "needs_information", label: "Needs info" },
  { value: "non_compliant", label: "Non-compliant" },
  { value: "clarification_requested", label: "Clarification requested" },
  { value: "escalated", label: "Escalated" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
];

function claimStatusDot(
  status: ClaimStatus,
  riskLevel: RiskLevel | null,
): { tone: DotTone; label: string } {
  if (status === "approved" || status === "compliant") {
    return { tone: "low", label: status === "approved" ? "Approved" : "Compliant" };
  }
  if (status === "rejected" || status === "non_compliant" || status === "escalated") {
    return {
      tone: "high",
      label:
        status === "rejected" ? "Rejected" : status === "escalated" ? "Escalated" : "Non-compliant",
    };
  }
  if (
    status === "needs_manual_correction" ||
    status === "clarification_requested" ||
    status === "needs_information"
  ) {
    return {
      tone: "medium",
      label:
        status === "needs_manual_correction"
          ? "Needs fix"
          : status === "clarification_requested"
            ? "Needs reply"
            : "Needs info",
    };
  }
  if (riskLevel === "high" || riskLevel === "critical") {
    return { tone: "high", label: status.replaceAll("_", " ") };
  }
  return { tone: "neutral", label: status.replaceAll("_", " ") };
}

function matchesSearch(claim: ClaimSummary, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return (
    (claim.vendorName ?? "").toLowerCase().includes(q) ||
    claim.claimNumber.toLowerCase().includes(q) ||
    (claim.invoiceNumber ?? "").toLowerCase().includes(q) ||
    claim.category.toLowerCase().includes(q) ||
    String(claim.totalAmount).includes(q)
  );
}

export function ClaimsListPage() {
  const user = useAuthStore((state) => state.user);
  const isEmployee = user?.role === "employee";

  const [statusFilter, setStatusFilter] = useState<ClaimStatus | "all">("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");

  const claimsQuery = useInfiniteQuery({
    queryKey: ["claims", "list", user?.id, statusFilter, categoryFilter],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      docketPorts.claims.list({
        status: statusFilter === "all" ? undefined : statusFilter,
        category: categoryFilter === "all" ? undefined : categoryFilter,
        limit: 20,
        offset: pageParam,
      }),
    getNextPageParam: (lastPage) => {
      const next = lastPage.offset + lastPage.items.length;
      return next < lastPage.total ? next : undefined;
    },
  });

  const showSkeleton = useDelayedLoading(claimsQuery.isLoading, 250);
  const allLoaded = useMemo(
    () => claimsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [claimsQuery.data],
  );
  const filtered = useMemo(
    () => allLoaded.filter((item) => matchesSearch(item, searchQuery)),
    [allLoaded, searchQuery],
  );
  const totalCount = claimsQuery.data?.pages[0]?.total ?? 0;
  const hasFilters =
    statusFilter !== "all" || categoryFilter !== "all" || searchQuery.trim() !== "";

  return (
    <section className="space-y-12">
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <PageTitle
          title={isEmployee ? "What have I sent?" : "All claims"}
          subtitle={
            totalCount > 0
              ? `${totalCount} claim${totalCount === 1 ? "" : "s"} recorded`
              : "Track submission status, clarifications, and final decisions."
          }
          mockFeature="claim_list_detail"
        />
        <TextLink asChild arrow="right">
          <Link to="/submit">Submit claim</Link>
        </TextLink>
      </div>

      <div className="grid gap-3 sm:grid-cols-12">
        <div className="sm:col-span-6">
          <label htmlFor="claims-search" className="sr-only">
            Search claims
          </label>
          <Input
            id="claims-search"
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search vendor, claim #, or invoice..."
          />
        </div>

        <div className="sm:col-span-3">
          <Select
            value={statusFilter}
            onValueChange={(val) => setStatusFilter(val as ClaimStatus | "all")}
          >
            <SelectTrigger aria-label="Filter by status">
              <SelectValue placeholder="All statuses" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              {CLAIM_STATUS_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="sm:col-span-3">
          <Select value={categoryFilter} onValueChange={setCategoryFilter}>
            <SelectTrigger aria-label="Filter by category">
              <SelectValue placeholder="All categories" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All categories</SelectItem>
              {EXPENSE_CATEGORIES.map((cat) => (
                <SelectItem key={cat.value} value={cat.value}>
                  {cat.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {hasFilters ? (
        <div className="flex flex-wrap items-center gap-2">
          {statusFilter !== "all" ? (
            <Button
              type="button"
              variant="outline"
              size="compact"
              className="min-h-9 px-2.5 font-mono text-meta"
              onClick={() => setStatusFilter("all")}
            >
              Status: {statusFilter.replaceAll("_", " ")} ×
            </Button>
          ) : null}
          {categoryFilter !== "all" ? (
            <Button
              type="button"
              variant="outline"
              size="compact"
              className="min-h-9 px-2.5 font-mono text-meta"
              onClick={() => setCategoryFilter("all")}
            >
              Category: {categoryFilter.replaceAll("_", " ")} ×
            </Button>
          ) : null}
          {searchQuery.trim() !== "" ? (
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
          <Button
            type="button"
            variant="text"
            size="compact"
            onClick={() => {
              setStatusFilter("all");
              setCategoryFilter("all");
              setSearchQuery("");
            }}
          >
            Clear filters
          </Button>
        </div>
      ) : null}

      {claimsQuery.isError && !claimsQuery.data ? (
        <ErrorState
          message="Could not load claims."
          cause={claimsQuery.error instanceof Error ? claimsQuery.error.message : undefined}
          requestId={
            claimsQuery.error instanceof DocketApiError ? claimsQuery.error.requestId : undefined
          }
          onRetry={() => void claimsQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="border-t border-line">
          <Row loading />
          <Row loading />
          <Row loading />
        </div>
      ) : null}

      {!claimsQuery.isLoading && !claimsQuery.isError ? (
        filtered.length === 0 ? (
          <Empty
            message={hasFilters ? "No matching claims." : "No claims submitted yet."}
            detail={
              hasFilters
                ? "Try clearing your status, category, or search filters."
                : "Upload an invoice to submit your first expense claim."
            }
            action={
              !hasFilters ? (
                <TextLink asChild arrow="right">
                  <Link to="/submit">Submit an invoice</Link>
                </TextLink>
              ) : claimsQuery.hasNextPage ? (
                <Button
                  type="button"
                  variant="outline"
                  disabled={claimsQuery.isFetchingNextPage}
                  onClick={() => void claimsQuery.fetchNextPage()}
                >
                  Load more claims
                </Button>
              ) : undefined
            }
          />
        ) : (
          <div className="space-y-6">
            <ul aria-label="Claims list" className="border-t border-line">
              {filtered.map((claim) => {
                const statusDot = claimStatusDot(claim.status, claim.riskLevel);
                return (
                  <li key={claim.id}>
                    <Row interactive className="px-2">
                      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                        <Link
                          to="/claims/$claimId"
                          params={{ claimId: claim.id }}
                          className="flex min-h-11 flex-1 flex-wrap items-center gap-3 focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                        >
                          <Dot tone={statusDot.tone} label={statusDot.label} />{" "}
                          <span className="font-semibold text-ink">
                            {claim.vendorName ?? "Unknown vendor"}
                          </span>{" "}
                          <span className="font-mono text-meta text-ink-2">
                            {claim.claimNumber}
                          </span>{" "}
                          <span className="font-mono text-meta text-ink-2">
                            {formatShortDate(claim.invoiceDate ?? claim.createdAt)} ·{" "}
                            {claim.category}
                          </span>
                        </Link>

                        <div className="flex items-center gap-4">
                          {claim.status === "needs_manual_correction" ? (
                            <TextLink asChild arrow="right" className="text-meta">
                              <Link to="/claims/$claimId/fix-fields" params={{ claimId: claim.id }}>
                                Fix fields
                              </Link>
                            </TextLink>
                          ) : null}
                          <Amount value={claim.totalAmount} currency={claim.currency} />
                        </div>
                      </div>
                    </Row>
                  </li>
                );
              })}
            </ul>

            {claimsQuery.hasNextPage ? (
              <div>
                <TextLink
                  href="#load-more-claims"
                  loading={claimsQuery.isFetchingNextPage}
                  onClick={(event) => {
                    event.preventDefault();
                    void claimsQuery.fetchNextPage();
                  }}
                >
                  Load more
                </TextLink>
              </div>
            ) : null}
          </div>
        )
      ) : null}

      {claimsQuery.isFetching && !showSkeleton ? (
        <Skeleton className="h-px w-full" label="Refreshing claims" />
      ) : null}
    </section>
  );
}
