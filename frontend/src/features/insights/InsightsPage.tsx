import { lazy, Suspense, useEffect, useState } from "react";
import { DocketApiError } from "@/api/client";
import { useInsightsQuery, useRunEvaluationMutation } from "@/features/insights/useInsights";
import { hasAnyRole, useAuthStore } from "@/lib/auth";
import { formatConfidence, formatShortDate } from "@/lib/format";
import {
  Button,
  ErrorState,
  Hairline,
  MockMarker,
  PageTitle,
  Skeleton,
  useDelayedLoading,
} from "@/ui";

const LazyFlaggedRateChart = lazy(() => import("@/features/insights/FlaggedRateChart"));

export function InsightsPage() {
  const user = useAuthStore((state) => state.user);
  const isAdmin = hasAnyRole(user, ["admin"]);

  const insightsQuery = useInsightsQuery();
  const runEvalMutation = useRunEvaluationMutation();
  const [evalProgress, setEvalProgress] = useState<number | null>(null);

  const isLoading = insightsQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  useEffect(() => {
    if (!runEvalMutation.isPending) {
      return;
    }
    setEvalProgress(20);
    const t1 = window.setTimeout(() => setEvalProgress(55), 180);
    const t2 = window.setTimeout(() => setEvalProgress(85), 420);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [runEvalMutation.isPending]);

  const handleRunEvaluation = async () => {
    try {
      await runEvalMutation.mutateAsync("docket-golden-q4-2026 (120 claims)");
      setEvalProgress(100);
    } catch {
      setEvalProgress(null);
    }
  };

  const data = insightsQuery.data;

  return (
    <section className="space-y-12">
      <PageTitle title="How is it doing?" mockFeature="insights_metrics" />

      {insightsQuery.isError ? (
        <ErrorState
          message="Could not load insights."
          cause={insightsQuery.error instanceof Error ? insightsQuery.error.message : undefined}
          requestId={
            insightsQuery.error instanceof DocketApiError
              ? insightsQuery.error.requestId
              : undefined
          }
          onRetry={() => void insightsQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-10">
          <div className="grid gap-8 sm:grid-cols-2 md:grid-cols-4">
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
          <Skeleton className="h-56 w-full" />
        </div>
      ) : null}

      {data && !isLoading ? (
        <div className="space-y-12">
          <dl className="grid gap-8 sm:grid-cols-2 md:grid-cols-4">
            <div className="space-y-1">
              <dd className="font-mono text-value font-semibold tracking-tight text-ink tabular-nums">
                {data.metrics.claimsAudited}
              </dd>
              <dt className="text-body text-ink-2">claims audited</dt>
            </div>
            <div className="space-y-1">
              <dd className="font-mono text-value font-semibold tracking-tight text-ink tabular-nums">
                {formatConfidence(data.metrics.flaggedRate)}
              </dd>
              <dt className="text-body text-ink-2">flagged</dt>
            </div>
            <div className="space-y-1">
              <dd className="font-mono text-value font-semibold tracking-tight text-ink tabular-nums">
                {data.metrics.duplicatesCaught}
              </dd>
              <dt className="text-body text-ink-2">duplicates caught</dt>
            </div>
            <div className="space-y-1">
              <dd className="font-mono text-value font-semibold tracking-tight text-ink tabular-nums">
                {formatConfidence(data.metrics.humanAgreementRate)}
              </dd>
              <dt className="text-body text-ink-2">agreement with humans</dt>
            </div>
          </dl>

          <Hairline />

          <Suspense fallback={<Skeleton className="h-56 w-full" />}>
            <LazyFlaggedRateChart series={data.metrics.flaggedSeries} />
          </Suspense>

          <Hairline />

          <section aria-labelledby="insights-eval-heading" className="space-y-4">
            <div className="flex flex-wrap items-baseline justify-between gap-4">
              <h2
                id="insights-eval-heading"
                className="font-mono text-meta uppercase tracking-wider text-ink-2"
              >
                Evaluation
              </h2>
              <MockMarker feature="eval_runner" />
            </div>

            <p className="text-body text-ink">
              Duplicate detection: {formatConfidence(data.latestEval.duplicatePrecision)} precision,{" "}
              {formatConfidence(data.latestEval.duplicateRecall)} recall. Routing accuracy:{" "}
              {formatConfidence(data.latestEval.routingAccuracy)}. Median latency:{" "}
              {data.latestEval.medianLatencySec}s. Cost per claim: {data.latestEval.costPerClaimInr}
            </p>

            <p className="font-mono text-meta text-ink-2">
              {data.latestEval.datasetName} · {formatShortDate(data.latestEval.runDate)}
            </p>

            {isAdmin ? (
              <div className="space-y-3 pt-2">
                <div className="flex flex-wrap items-center gap-4">
                  <Button
                    type="button"
                    variant="text"
                    disabled={runEvalMutation.isPending}
                    onClick={handleRunEvaluation}
                    className="px-0 underline underline-offset-4"
                  >
                    {runEvalMutation.isPending ? "Running evaluation..." : "Run evaluation"}
                  </Button>
                  {evalProgress !== null ? (
                    <span
                      role="status"
                      aria-live="polite"
                      className="font-mono text-meta text-ink-2 tabular-nums"
                    >
                      {runEvalMutation.isPending
                        ? `${evalProgress}%`
                        : `Completed (${evalProgress}%)`}
                    </span>
                  ) : null}
                </div>

                {runEvalMutation.isError ? (
                  <ErrorState
                    message="Could not start evaluation run."
                    cause={
                      runEvalMutation.error instanceof Error
                        ? runEvalMutation.error.message
                        : undefined
                    }
                    requestId={
                      runEvalMutation.error instanceof DocketApiError
                        ? runEvalMutation.error.requestId
                        : undefined
                    }
                  />
                ) : null}
              </div>
            ) : null}
          </section>
        </div>
      ) : null}
    </section>
  );
}
