import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import type { ClaimTrace, TraceStep } from "@/api/schemas";
import { ClaimSubnav } from "@/features/claim/ClaimSubnav";
import { useClaimDetailQuery } from "@/features/claim/useClaim";
import { useClaimTraceQuery } from "@/features/trace/useTrace";
import { formatAmount } from "@/lib/format";
import {
  Button,
  Dot,
  Empty,
  ErrorState,
  PageTitle,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

export interface TracePageProps {
  claimId: string;
}

type TraceStepFilter = "all" | "errors_retries" | "fallback";

type TimelineBlock =
  | { kind: "single"; step: TraceStep }
  | { kind: "parallel"; groupName: string; steps: TraceStep[] };

function groupTimelineSteps(steps: TraceStep[]): TimelineBlock[] {
  const blocks: TimelineBlock[] = [];
  for (const step of steps) {
    const group = step.parallelGroup?.trim();
    if (!group) {
      blocks.push({ kind: "single", step });
      continue;
    }
    const prev = blocks[blocks.length - 1];
    if (prev && prev.kind === "parallel" && prev.groupName === group) {
      prev.steps.push(step);
    } else {
      blocks.push({ kind: "parallel", groupName: group, steps: [step] });
    }
  }
  return blocks;
}

function computeAxisBounds(trace: ClaimTrace): { originMs: number; totalSpanMs: number } {
  const validStarts = trace.steps
    .map((s) => Date.parse(s.startedAt))
    .filter((ms) => Number.isFinite(ms));

  const originMs = validStarts.length > 0 ? Math.min(...validStarts) : 0;
  let maxEndOffset = trace.totalDurationMs;

  for (const step of trace.steps) {
    const parsed = Date.parse(step.startedAt);
    const offset = Number.isFinite(parsed) ? Math.max(0, parsed - originMs) : 0;
    const end = offset + step.durationMs;
    if (end > maxEndOffset) {
      maxEndOffset = end;
    }
  }

  return {
    originMs,
    totalSpanMs: Math.max(1, maxEndOffset),
  };
}

function formatDurationMs(ms: number): string {
  if (ms >= 1000) {
    return `${(ms / 1000).toFixed(2)}s (${ms}ms)`;
  }
  return `${ms}ms`;
}

function TimelineBar({
  startPct,
  endPct,
  hasError,
}: {
  startPct: number;
  endPct: number;
  hasError: boolean;
}) {
  const clampedStart = Math.max(0, Math.min(99, startPct));
  const clampedEnd = Math.max(clampedStart + 1.5, Math.min(100, endPct));

  return (
    <svg
      viewBox="0 0 100 10"
      preserveAspectRatio="none"
      aria-hidden="true"
      className="h-2.5 w-full"
    >
      <line x1="0" y1="5" x2="100" y2="5" stroke="var(--color-line)" strokeWidth="0.7" />
      <line
        x1={clampedStart}
        y1="5"
        x2={clampedEnd}
        y2="5"
        stroke={hasError ? "var(--color-risk-high)" : "var(--color-ink)"}
        strokeWidth="1.2"
      />
      <line
        x1={clampedStart}
        y1="2"
        x2={clampedStart}
        y2="8"
        stroke={hasError ? "var(--color-risk-high)" : "var(--color-ink)"}
        strokeWidth="0.9"
      />
      <line
        x1={clampedEnd}
        y1="2"
        x2={clampedEnd}
        y2="8"
        stroke={hasError ? "var(--color-risk-high)" : "var(--color-ink)"}
        strokeWidth="0.9"
      />
    </svg>
  );
}

function TraceStepCard({
  step,
  originMs,
  totalSpanMs,
  compact = false,
}: {
  step: TraceStep;
  originMs: number;
  totalSpanMs: number;
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);

  const parsedStart = Date.parse(step.startedAt);
  const offsetMs = Number.isFinite(parsedStart) ? Math.max(0, parsedStart - originMs) : 0;
  const startPct = (offsetMs / totalSpanMs) * 100;
  const endPct = ((offsetMs + step.durationMs) / totalSpanMs) * 100;
  const totalTokens = step.tokensIn + step.tokensOut;
  const hasRawPayload = Boolean(step.inputPreview || step.outputPreview);

  return (
    <div className={compact ? "space-y-2 border-l border-line pl-3" : "space-y-3"}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <p className="text-body font-semibold text-ink">{step.agent}</p>
          <p className="font-mono text-meta text-ink-2">{step.tool}</p>
        </div>
        <span className="font-mono text-meta text-ink tabular-nums">{step.durationMs}ms</span>
      </div>

      <TimelineBar startPct={startPct} endPct={endPct} hasError={Boolean(step.error)} />

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-meta text-ink-2 tabular-nums">
        <span>@{offsetMs}ms</span>
        {totalTokens > 0 ? (
          <span>
            {totalTokens} tok ({step.tokensIn}/{step.tokensOut})
          </span>
        ) : null}
        {step.model ? <span>{step.model}</span> : null}
        {step.usedFallback ? <span className="text-ink-2">fallback model used</span> : null}
        {step.injectedFailure ? (
          <Dot tone="high" label={`Injected: ${step.injectedFailure}`} className="text-meta" />
        ) : null}
        {step.retries > 0 ? (
          <Dot tone="medium" label={`${step.retries} retries`} className="text-meta" />
        ) : null}
      </div>

      {step.error ? (
        <div className="space-y-1">
          <Dot tone="high" label="Failed" />
          <p className="font-mono text-meta text-ink-2">{step.error}</p>
        </div>
      ) : null}

      {hasRawPayload ? (
        <div className="space-y-2">
          <Button
            type="button"
            variant="text"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="px-0 text-meta text-ink-2 hover:bg-transparent hover:text-ink"
          >
            {expanded ? "Hide" : "Show"}
          </Button>
          {expanded ? (
            <div className="space-y-3 border-l border-line pl-3">
              {step.inputPreview ? (
                <div className="space-y-1">
                  <p className="font-mono text-meta font-semibold text-ink-2">Input</p>
                  <pre className="overflow-x-auto bg-paper-2 p-2 font-mono text-meta text-ink whitespace-pre-wrap">
                    {step.inputPreview}
                  </pre>
                </div>
              ) : null}
              {step.outputPreview ? (
                <div className="space-y-1">
                  <p className="font-mono text-meta font-semibold text-ink-2">Output</p>
                  <pre className="overflow-x-auto bg-paper-2 p-2 font-mono text-meta text-ink whitespace-pre-wrap">
                    {step.outputPreview}
                  </pre>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function TracePage({ claimId }: TracePageProps) {
  const claimQuery = useClaimDetailQuery(claimId);
  const traceQuery = useClaimTraceQuery(claimId);
  const [stepFilter, setStepFilter] = useState<TraceStepFilter>("all");
  const [copiedThread, setCopiedThread] = useState(false);

  const isLoading = traceQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  const trace = traceQuery.data;
  const filteredSteps = (trace?.steps ?? []).filter((step) => {
    if (stepFilter === "errors_retries") {
      return Boolean(step.error) || step.retries > 0 || Boolean(step.injectedFailure);
    }
    if (stepFilter === "fallback") {
      return step.usedFallback;
    }
    return true;
  });
  const blocks = trace ? groupTimelineSteps(filteredSteps) : [];
  const axis = trace ? computeAxisBounds(trace) : { originMs: 0, totalSpanMs: 1 };

  const handleCopyThread = () => {
    if (!trace?.threadId || !navigator.clipboard?.writeText) {
      return;
    }
    void navigator.clipboard.writeText(trace.threadId).then(() => {
      setCopiedThread(true);
      window.setTimeout(() => setCopiedThread(false), 1800);
    });
  };

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>

      <PageTitle
        title="Trace"
        subtitle={
          claimQuery.data
            ? `${claimQuery.data.vendorName ?? "Unknown vendor"} · ${claimQuery.data.claimNumber}`
            : undefined
        }
        isMock={isFeatureMocked("workflow_trace")}
      />

      <ClaimSubnav
        claimId={claimId}
        active="trace"
        showFixFields={claimQuery.data?.status === "needs_manual_correction"}
      />

      {traceQuery.isError ? (
        <ErrorState
          message="Could not load workflow trace."
          cause={traceQuery.error instanceof Error ? traceQuery.error.message : undefined}
          requestId={
            traceQuery.error instanceof DocketApiError ? traceQuery.error.requestId : undefined
          }
          onRetry={() => void traceQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-6">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
      ) : null}

      {trace && !isLoading ? (
        trace.steps.length === 0 ? (
          <Empty
            message="No execution steps recorded."
            detail="This claim has not run through the pipeline yet."
          />
        ) : (
          <div className="space-y-10">
            <dl className="flex flex-wrap gap-x-8 gap-y-3 border border-line bg-paper-2/60 p-4">
              <div>
                <dt className="font-mono text-meta text-ink-2">Total duration</dt>
                <dd className="font-mono text-body font-semibold text-ink tabular-nums">
                  {formatDurationMs(trace.totalDurationMs)}
                </dd>
              </div>
              <div>
                <dt className="font-mono text-meta text-ink-2">Tokens</dt>
                <dd className="font-mono text-body font-semibold text-ink tabular-nums">
                  {trace.totalTokens}
                </dd>
              </div>
              <div>
                <dt className="font-mono text-meta text-ink-2">Cost</dt>
                <dd className="font-mono text-body font-semibold text-ink tabular-nums">
                  {formatAmount(trace.totalCostInr, "INR")}
                </dd>
              </div>
              <div>
                <dt className="font-mono text-meta text-ink-2">Thread</dt>
                <dd className="flex items-center gap-2 font-mono text-body text-ink-2">
                  <span>{trace.threadId || "—"}</span>
                  {trace.threadId ? (
                    <Button type="button" variant="text" size="compact" onClick={handleCopyThread}>
                      {copiedThread ? "Copied" : "Copy"}
                    </Button>
                  ) : null}
                </dd>
              </div>
            </dl>

            <fieldset className="flex flex-wrap gap-2 border-0 p-0">
              <legend className="sr-only">Filter trace steps</legend>
              {(
                [
                  { value: "all", label: "All steps" },
                  { value: "errors_retries", label: "Errors & retries" },
                  { value: "fallback", label: "Fallback only" },
                ] as const
              ).map((option) => (
                <Button
                  key={option.value}
                  type="button"
                  size="compact"
                  variant={stepFilter === option.value ? "primary" : "outline"}
                  onClick={() => setStepFilter(option.value)}
                >
                  {option.label}
                </Button>
              ))}
            </fieldset>

            <div className="space-y-2">
              <div className="flex items-center justify-between font-mono text-meta text-ink-2 tabular-nums">
                <span>0ms</span>
                <span>{Math.round(axis.totalSpanMs / 2)}ms</span>
                <span>{axis.totalSpanMs}ms</span>
              </div>
              <svg
                viewBox="0 0 100 6"
                preserveAspectRatio="none"
                aria-hidden="true"
                className="h-1.5 w-full"
              >
                <line x1="0" y1="3" x2="100" y2="3" stroke="var(--color-line)" strokeWidth="1" />
                <line x1="0" y1="0" x2="0" y2="6" stroke="var(--color-ink-2)" strokeWidth="0.6" />
                <line x1="50" y1="1" x2="50" y2="5" stroke="var(--color-line)" strokeWidth="0.6" />
                <line
                  x1="100"
                  y1="0"
                  x2="100"
                  y2="6"
                  stroke="var(--color-ink-2)"
                  strokeWidth="0.6"
                />
              </svg>
            </div>

            {blocks.length === 0 ? (
              <Empty
                message="No execution steps match the active filter."
                detail="Switch back to All steps to view the full timeline."
              />
            ) : (
              <ol aria-label="Workflow execution timeline" className="border-t border-line">
                {blocks.map((block, index) => {
                  if (block.kind === "single") {
                    return (
                      <li key={block.step.id} className="border-b border-line py-5">
                        <TraceStepCard
                          step={block.step}
                          originMs={axis.originMs}
                          totalSpanMs={axis.totalSpanMs}
                        />
                      </li>
                    );
                  }

                  return (
                    <li
                      key={`${block.groupName}-${index}`}
                      aria-label="Parallel agent steps"
                      className="space-y-4 border-b border-line py-5"
                    >
                      <p className="font-mono text-meta text-ink-2">
                        Parallel execution · {block.steps.length} agents on shared axis
                      </p>
                      <div className="grid gap-6 md:grid-cols-3">
                        {block.steps.map((step) => (
                          <TraceStepCard
                            key={step.id}
                            step={step}
                            originMs={axis.originMs}
                            totalSpanMs={axis.totalSpanMs}
                            compact
                          />
                        ))}
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        )
      ) : null}
    </section>
  );
}
