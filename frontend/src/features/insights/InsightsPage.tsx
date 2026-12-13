import { lazy, Suspense, useId, useState } from "react";
import { DocketApiError } from "@/api/client";
import { useInsightsQuery, useRunEvaluationMutation } from "@/features/insights/useInsights";
import { hasAnyRole, useAuthStore } from "@/lib/auth";
import { formatAmount, formatConfidence, formatShortDate } from "@/lib/format";
import {
  Button,
  ErrorState,
  Field,
  Hairline,
  Input,
  MockMarker,
  PageTitle,
  Skeleton,
  useDelayedLoading,
} from "@/ui";

const LazyFlaggedRateChart = lazy(() => import("@/features/insights/FlaggedRateChart"));

const DEFAULT_DATASET = "docket-golden-q4-2026 (120 claims)";

export function InsightsPage() {
  const user = useAuthStore((state) => state.user);
  const isAdmin = hasAnyRole(user, ["admin"]);
  const datasetInputId = useId();

  const insightsQuery = useInsightsQuery();
  const runEvalMutation = useRunEvaluationMutation();
  const [datasetName, setDatasetName] = useState(DEFAULT_DATASET);
  const [evalCompleted, setEvalCompleted] = useState(false);

  const isLoading = insightsQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  const handleRunEvaluation = async () => {
    setEvalCompleted(false);
    try {
      await runEvalMutation.mutateAsync(datasetName.trim() || DEFAULT_DATASET);
      setEvalCompleted(true);
    } catch {
      setEvalCompleted(false);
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
          <dl className="grid gap-6 sm:grid-cols-2 md:grid-cols-3">
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {data.metrics.claimsAudited}
              </dd>
              <dt className="text-body text-ink-2">claims audited</dt>
            </div>
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {formatConfidence(data.metrics.flaggedRate)}
              </dd>
              <dt className="text-body text-ink-2">flagged</dt>
            </div>
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {data.metrics.duplicatesCaught}
              </dd>
              <dt className="text-body text-ink-2">duplicates caught</dt>
            </div>
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {formatConfidence(data.metrics.humanAgreementRate)}
              </dd>
              <dt className="text-body text-ink-2">agreement with humans</dt>
            </div>
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {data.metrics.medianLatencySec.toFixed(1)}s
              </dd>
              <dt className="text-body text-ink-2">median latency</dt>
            </div>
            <div className="space-y-1 border-t border-line pt-4">
              <dd className="font-mono text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink tabular-nums sm:text-value">
                {formatAmount(data.metrics.costPerClaimInr, "INR")}
              </dd>
              <dt className="text-body text-ink-2">avg cost per claim</dt>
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
              {data.latestEval.medianLatencySec}s. Cost per claim:{" "}
              {formatAmount(data.latestEval.costPerClaimInr, "INR")}
            </p>

            <p className="font-mono text-meta text-ink-2">
              {data.latestEval.datasetName} · {formatShortDate(data.latestEval.runDate)}
            </p>

            {isAdmin ? (
              <div className="space-y-4 pt-2">
                <div className="max-w-md">
                  <Field id={datasetInputId} label="Evaluation dataset">
                    <Input
                      id={datasetInputId}
                      type="text"
                      value={datasetName}
                      onChange={(e) => setDatasetName(e.target.value)}
                      className="font-mono text-meta"
                    />
                  </Field>
                </div>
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
                  {runEvalMutation.isPending || evalCompleted ? (
                    <span
                      role="status"
                      aria-live="polite"
                      className="font-mono text-meta text-ink-2 tabular-nums"
                    >
                      {runEvalMutation.isPending
                        ? "Evaluating claim dataset (precision, recall & routing)..."
                        : `Completed (${data.latestEval.progressPercent}%) — ${formatConfidence(data.latestEval.duplicatePrecision)} precision, ${formatConfidence(data.latestEval.duplicateRecall)} recall`}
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
