import { Link } from "@tanstack/react-router";
import { createColumnHelper, flexRender, tableFeatures, useTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import Papa from "papaparse";
import { useMemo, useRef, useState } from "react";
import { DocketApiError } from "@/api/client";
import type { AuditEvent } from "@/api/schemas";
import { useAuditEventsQuery, useVerifyAuditChainMutation } from "@/features/log/useLog";
import { formatTimestamp } from "@/lib/format";
import {
  Button,
  Dot,
  Empty,
  ErrorState,
  Input,
  MockMarker,
  Skeleton,
  useDelayedLoading,
} from "@/ui";

export interface AuditTabProps {
  claimIdFilter?: string;
  onClaimIdFilterChange: (claimId?: string) => void;
}

const auditFeatures = tableFeatures({});
const columnHelper = createColumnHelper<typeof auditFeatures, AuditEvent>();

export function AuditTab({ claimIdFilter, onClaimIdFilterChange }: AuditTabProps) {
  const [filterDraft, setFilterDraft] = useState(claimIdFilter ?? "");
  const auditQuery = useAuditEventsQuery({
    claimId: claimIdFilter || undefined,
    limit: 500,
  });
  const verifyMutation = useVerifyAuditChainMutation();
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const isLoading = auditQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);
  const events = auditQuery.data ?? [];

  const columns = useMemo(
    () =>
      columnHelper.columns([
        columnHelper.accessor("createdAt", {
          id: "time",
          header: "Time",
          cell: (info) => (
            <span className="whitespace-nowrap">
              {formatTimestamp(info.getValue(), { includeZone: true })}
            </span>
          ),
        }),
        columnHelper.accessor((row) => row.actorName ?? row.actorType, {
          id: "actor",
          header: "Actor",
          cell: (info) => info.getValue(),
        }),
        columnHelper.accessor("eventType", {
          id: "action",
          header: "Action",
          cell: (info) => info.getValue(),
        }),
        columnHelper.accessor((row) => row.claimNumber ?? row.claimId ?? null, {
          id: "claim",
          header: "Claim",
          cell: (info) => {
            const row = info.row.original;
            const label = row.claimNumber ?? row.claimId?.slice(0, 8);
            if (!row.claimId || !label) {
              return "—";
            }
            return (
              <Link
                to="/claims/$claimId"
                params={{ claimId: row.claimId }}
                className="underline underline-offset-4 hover:text-ink-2 focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
              >
                {label}
              </Link>
            );
          },
        }),
        columnHelper.accessor("hash", {
          id: "hash",
          header: "Hash",
          cell: (info) => {
            const hash = info.getValue();
            return <span title={hash}>{hash.slice(0, 12)}</span>;
          },
        }),
      ]),
    [],
  );

  const table = useTable({
    features: auditFeatures,
    columns,
    data: events,
  });

  const rows = table.getRowModel().rows;

  const rowVirtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 44,
    initialRect: { width: 880, height: 440 },
    overscan: 8,
  });

  const virtualItems = rowVirtualizer.getVirtualItems();
  const visibleRowIndexes =
    virtualItems.length > 0
      ? virtualItems.map((item) => item.index)
      : rows.slice(0, 25).map((_, index) => index);
  const paddingTop = virtualItems.length > 0 ? (virtualItems[0]?.start ?? 0) : 0;
  const paddingBottom =
    virtualItems.length > 0
      ? Math.max(
          0,
          rowVirtualizer.getTotalSize() - (virtualItems[virtualItems.length - 1]?.end ?? 0),
        )
      : 0;

  const handleExportCsv = () => {
    const csvRows = events.map((ev) => ({
      time: formatTimestamp(ev.createdAt, { includeZone: true }),
      actor: ev.actorName ?? ev.actorType,
      action: ev.eventType,
      claim: ev.claimNumber ?? ev.claimId ?? "",
      hash: ev.hash,
      prev_hash: ev.prevHash,
    }));
    const csv = Papa.unparse(csvRows);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "docket-audit-log.csv";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const handleApplyFilter = (event: React.FormEvent) => {
    event.preventDefault();
    onClaimIdFilterChange(filterDraft.trim() || undefined);
  };

  const verifyResult = verifyMutation.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <form onSubmit={handleApplyFilter} className="flex flex-wrap items-center gap-2">
          <label htmlFor="audit-claim-filter" className="sr-only">
            Filter by claim ID
          </label>
          <Input
            id="audit-claim-filter"
            type="text"
            placeholder="Filter claim ID"
            value={filterDraft}
            onChange={(e) => setFilterDraft(e.target.value)}
            className="w-56 font-mono text-meta"
          />
          <Button type="submit" variant="text" size="compact">
            Filter
          </Button>
          {claimIdFilter ? (
            <Button
              type="button"
              variant="text"
              size="compact"
              onClick={() => {
                setFilterDraft("");
                onClaimIdFilterChange(undefined);
              }}
            >
              Clear
            </Button>
          ) : null}
        </form>

        <div className="flex flex-wrap items-center gap-4">
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="text"
              disabled={verifyMutation.isPending}
              onClick={() => verifyMutation.mutate()}
              className="underline underline-offset-4"
            >
              {verifyMutation.isPending ? "Verifying..." : "Verify chain"}
            </Button>
            <MockMarker feature="audit_chain_verify" />
          </div>

          <Button
            type="button"
            variant="text"
            disabled={events.length === 0}
            onClick={handleExportCsv}
            className="underline underline-offset-4"
          >
            Export CSV
          </Button>
        </div>
      </div>

      {verifyResult ? (
        <div role="status" aria-live="polite" className="border-t border-line pt-3">
          {verifyResult.intact ? (
            <Dot
              tone="low"
              label={`Chain intact (${verifyResult.checkedCount} events)`}
              className="font-mono text-meta"
            />
          ) : (
            <div className="space-y-1">
              <Dot
                tone="high"
                label={`Broken at ${verifyResult.brokenEventId ?? "unknown event"}`}
                className="font-mono text-meta"
              />
              {verifyResult.brokenReason ? (
                <p className="font-mono text-meta text-ink-2">{verifyResult.brokenReason}</p>
              ) : null}
            </div>
          )}
        </div>
      ) : null}

      {verifyMutation.isError ? (
        <ErrorState
          message="Could not verify audit hash chain."
          cause={verifyMutation.error instanceof Error ? verifyMutation.error.message : undefined}
          requestId={
            verifyMutation.error instanceof DocketApiError
              ? verifyMutation.error.requestId
              : undefined
          }
        />
      ) : null}

      {auditQuery.isError ? (
        <ErrorState
          message="Could not load audit events."
          cause={auditQuery.error instanceof Error ? auditQuery.error.message : undefined}
          requestId={
            auditQuery.error instanceof DocketApiError ? auditQuery.error.requestId : undefined
          }
          onRetry={() => void auditQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-3 border-t border-line pt-4">
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : null}

      {!isLoading && !auditQuery.isError ? (
        events.length === 0 ? (
          <Empty
            message="No audit events found."
            detail={claimIdFilter ? "No events match this claim ID filter." : undefined}
          />
        ) : (
          <div ref={scrollRef} className="max-h-96 overflow-auto border-t border-b border-line">
            <table
              aria-label="Audit events log"
              className="w-full border-collapse text-left font-mono text-meta text-ink"
            >
              <thead className="sticky top-0 bg-paper">
                {table.getHeaderGroups().map((headerGroup) => (
                  <tr key={headerGroup.id} className="border-b border-line text-ink-2">
                    {headerGroup.headers.map((header) => (
                      <th key={header.id} scope="col" className="py-2.5 pr-4 font-normal">
                        {flexRender(header.column.columnDef.header, header.getContext())}
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
              <tbody>
                {paddingTop > 0 ? (
                  <tr>
                    <td colSpan={columns.length} className="p-0" height={paddingTop} />
                  </tr>
                ) : null}

                {visibleRowIndexes.map((rowIndex) => {
                  const row = rows[rowIndex];
                  if (!row) {
                    return null;
                  }
                  return (
                    <tr
                      key={row.id}
                      className="border-b border-line transition-colors duration-150 hover:bg-paper-2"
                    >
                      {row.getAllCells().map((cell) => (
                        <td key={cell.id} className="py-2.5 pr-4 align-top tabular-nums">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      ))}
                    </tr>
                  );
                })}

                {paddingBottom > 0 ? (
                  <tr>
                    <td colSpan={columns.length} className="p-0" height={paddingBottom} />
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        )
      ) : null}
    </div>
  );
}
