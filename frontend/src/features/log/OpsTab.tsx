import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { DocketApiError } from "@/api/client";
import type { AgentType, FailureSimulationConfig, Job } from "@/api/schemas";
import {
  useDrainClaimsMutation,
  useDrainPoliciesMutation,
  useFailureSimulationQuery,
  useOpsJobsQuery,
  useReadinessQuery,
  useRetryJobMutation,
  useSetFailureSimulationMutation,
} from "@/features/log/useLog";
import { formatAmount } from "@/lib/format";
import {
  Button,
  Dot,
  type DotTone,
  Empty,
  ErrorState,
  Hairline,
  MockMarker,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  useDelayedLoading,
} from "@/ui";

const AGENT_OPTIONS: ReadonlyArray<{ value: AgentType; label: string }> = [
  { value: "policy_rag", label: "policy_rag" },
  { value: "validation", label: "validation" },
  { value: "duplicate", label: "duplicate" },
  { value: "synthesis", label: "synthesis" },
];

const MODE_OPTIONS: ReadonlyArray<{
  value: FailureSimulationConfig["mode"];
  label: string;
}> = [
  { value: "transient", label: "transient" },
  { value: "http_500", label: "http_500" },
  { value: "timeout", label: "timeout" },
];

const JOB_STATUS_FILTERS: ReadonlyArray<{ value: "all" | Job["status"]; label: string }> = [
  { value: "all", label: "All statuses" },
  { value: "failed", label: "Failed" },
  { value: "running", label: "Running" },
  { value: "retrying", label: "Retrying" },
  { value: "completed", label: "Completed" },
];

function jobStatusDot(status: Job["status"]): { tone: DotTone; label: string } {
  switch (status) {
    case "completed":
      return { tone: "low", label: "Completed" };
    case "failed":
      return { tone: "high", label: "Failed" };
    case "retrying":
      return { tone: "medium", label: "Retrying" };
    case "running":
      return { tone: "medium", label: "Running" };
    default:
      return { tone: "neutral", label: "Queued" };
  }
}

export function OpsTab() {
  const jobsQuery = useOpsJobsQuery(true);
  const simQuery = useFailureSimulationQuery(true);
  const readinessQuery = useReadinessQuery(true);
  const retryMutation = useRetryJobMutation();
  const setSimMutation = useSetFailureSimulationMutation();
  const drainClaimsMutation = useDrainClaimsMutation();
  const drainPoliciesMutation = useDrainPoliciesMutation();
  const [jobStatusFilter, setJobStatusFilter] = useState<"all" | Job["status"]>("all");
  const [drainNotice, setDrainNotice] = useState<string | null>(null);

  const isLoading = jobsQuery.isLoading || simQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  const jobs = jobsQuery.data ?? [];
  const filteredJobs =
    jobStatusFilter === "all" ? jobs : jobs.filter((job) => job.status === jobStatusFilter);
  const failedJobs = jobs.filter((job) => job.status === "failed");
  const simConfig = simQuery.data ?? {
    enabled: false,
    agent: "policy_rag" as AgentType,
    mode: "transient" as const,
  };

  const handleToggleFailure = (enabled: boolean) => {
    setSimMutation.mutate({
      ...simConfig,
      enabled,
    });
  };

  const handleAgentChange = (agent: AgentType) => {
    setSimMutation.mutate({
      ...simConfig,
      agent,
    });
  };

  const handleModeChange = (mode: FailureSimulationConfig["mode"]) => {
    setSimMutation.mutate({
      ...simConfig,
      mode,
    });
  };

  const handleDrain = async (kind: "claims" | "policies") => {
    setDrainNotice(null);
    const res =
      kind === "claims"
        ? await drainClaimsMutation.mutateAsync()
        : await drainPoliciesMutation.mutateAsync();
    setDrainNotice(
      `Drained ${kind}: ${res.processedCount} processed, ${res.requeuedCount} requeued, ${res.dlqCount} DLQ.`,
    );
  };

  const readiness = readinessQuery.data;

  return (
    <div className="space-y-10">
      {/* Worker readiness & manual drain */}
      <section aria-labelledby="ops-worker-heading" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2
            id="ops-worker-heading"
            className="font-mono text-meta uppercase tracking-wider text-ink-2"
          >
            Worker &amp; readiness
          </h2>
          {readiness ? (
            <Dot
              tone={readiness.status === "ready" ? "low" : "medium"}
              label={readiness.status === "ready" ? "System ready" : "Degraded"}
              className="font-mono text-meta"
            />
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-b border-line py-4">
          <div className="flex flex-wrap items-center gap-4 font-mono text-meta text-ink-2">
            {readiness ? (
              <>
                {Object.entries(readiness.checks).map(([key, ok]) => (
                  <span key={key}>
                    {key}: {ok ? "ok" : "down"}
                  </span>
                ))}
                {readiness.llm ? (
                  <span>
                    llm ({readiness.llm.provider}):{" "}
                    {readiness.llm.reachable ? "reachable" : "offline"}
                  </span>
                ) : null}
              </>
            ) : (
              <span>Checking worker readiness...</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="compact"
              disabled={drainClaimsMutation.isPending}
              onClick={() => void handleDrain("claims")}
            >
              {drainClaimsMutation.isPending ? "Draining claims..." : "Drain claim queue"}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="compact"
              disabled={drainPoliciesMutation.isPending}
              onClick={() => void handleDrain("policies")}
            >
              {drainPoliciesMutation.isPending ? "Draining policies..." : "Drain policy queue"}
            </Button>
          </div>
        </div>

        {drainNotice ? (
          <p role="status" className="font-mono text-meta text-ink-2">
            {drainNotice}
          </p>
        ) : null}
      </section>

      <Hairline />
      {/* Failure simulation switch */}
      <section aria-labelledby="ops-sim-heading" className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <h2
            id="ops-sim-heading"
            className="font-mono text-meta uppercase tracking-wider text-ink-2"
          >
            Simulate failure
          </h2>
          <MockMarker feature="failure_simulation" />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-b border-line py-4">
          <div className="flex flex-wrap items-center gap-4">
            <label htmlFor="ops-sim-agent" className="text-body text-ink-2">
              Agent
            </label>
            <Select
              value={simConfig.agent}
              onValueChange={(val) => handleAgentChange(val as AgentType)}
              disabled={setSimMutation.isPending}
            >
              <SelectTrigger id="ops-sim-agent" className="w-40 font-mono text-meta">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {AGENT_OPTIONS.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            <label htmlFor="ops-sim-mode" className="text-body text-ink-2">
              Mode
            </label>
            <Select
              value={simConfig.mode}
              onValueChange={(val) => handleModeChange(val as FailureSimulationConfig["mode"])}
              disabled={setSimMutation.isPending}
            >
              <SelectTrigger id="ops-sim-mode" className="w-36 font-mono text-meta">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MODE_OPTIONS.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="flex items-center gap-3">
            <Switch
              id="simulate-failure-switch"
              checked={simConfig.enabled}
              disabled={setSimMutation.isPending}
              onCheckedChange={handleToggleFailure}
              aria-label="Simulate failure"
            />
            <label htmlFor="simulate-failure-switch" className="font-mono text-meta text-ink">
              {simConfig.enabled ? "On" : "Off"}
            </label>
          </div>
        </div>

        <p className="text-body text-ink-2">
          Warning: affects live claim processing runs and triggers retries or fallback routing while
          enabled.
        </p>

        {setSimMutation.isError ? (
          <ErrorState
            message="Could not update failure simulation state."
            cause={setSimMutation.error instanceof Error ? setSimMutation.error.message : undefined}
            requestId={
              setSimMutation.error instanceof DocketApiError
                ? setSimMutation.error.requestId
                : undefined
            }
          />
        ) : null}
      </section>

      <Hairline />

      {/* Failed jobs (DLQ retry) */}
      <section aria-labelledby="ops-failed-heading" className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <h2
            id="ops-failed-heading"
            className="font-mono text-meta uppercase tracking-wider text-ink-2"
          >
            Failed jobs
          </h2>
          <MockMarker feature="failed_jobs_retry" />
        </div>

        {retryMutation.isError ? (
          <ErrorState
            message="Could not retry the failed job."
            cause={retryMutation.error instanceof Error ? retryMutation.error.message : undefined}
            requestId={
              retryMutation.error instanceof DocketApiError
                ? retryMutation.error.requestId
                : undefined
            }
          />
        ) : null}

        {failedJobs.length === 0 ? (
          <Empty
            message="No failed jobs."
            detail="Dead-lettered claim or policy jobs will appear here for manual retry."
          />
        ) : (
          <ul aria-label="Failed jobs" className="border-t border-line">
            {failedJobs.map((job) => (
              <li
                key={job.id}
                className="flex flex-wrap items-center justify-between gap-4 border-b border-line py-4"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-3">
                    {job.jobType === "claim_processing" ? (
                      <Link
                        to="/claims/$claimId"
                        params={{ claimId: job.targetId }}
                        className="font-mono text-body font-semibold text-ink underline underline-offset-4 hover:text-ink-2"
                      >
                        {job.targetLabel}
                      </Link>
                    ) : (
                      <span className="font-mono text-body font-semibold text-ink">
                        {job.targetLabel}
                      </span>
                    )}
                    <span className="font-mono text-meta text-ink-2">
                      {job.agent ?? job.jobType} · {job.attempts}/{job.maxRetries} attempts
                    </span>
                  </div>
                  {job.error ? <p className="font-mono text-meta text-ink-2">{job.error}</p> : null}
                </div>

                <Button
                  type="button"
                  variant="text"
                  disabled={retryMutation.isPending}
                  onClick={() => retryMutation.mutate(job.id)}
                  className="underline underline-offset-4"
                >
                  Retry
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <Hairline />

      {/* Runs table */}
      <section aria-labelledby="ops-runs-heading" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2
            id="ops-runs-heading"
            className="font-mono text-meta uppercase tracking-wider text-ink-2"
          >
            Runs
          </h2>
          <Select
            value={jobStatusFilter}
            onValueChange={(val) => setJobStatusFilter(val as "all" | Job["status"])}
          >
            <SelectTrigger
              aria-label="Filter job runs by status"
              className="w-40 font-mono text-meta"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {JOB_STATUS_FILTERS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {jobsQuery.isError ? (
          <ErrorState
            message="Could not load job runs."
            cause={jobsQuery.error instanceof Error ? jobsQuery.error.message : undefined}
            requestId={
              jobsQuery.error instanceof DocketApiError ? jobsQuery.error.requestId : undefined
            }
            onRetry={() => void jobsQuery.refetch()}
          />
        ) : null}

        {showSkeleton ? (
          <div className="space-y-3">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : null}

        {!isLoading && !jobsQuery.isError ? (
          filteredJobs.length === 0 ? (
            <Empty message="No job runs match the selected status." />
          ) : (
            <>
              <ul aria-label="Pipeline runs" className="border-t border-line md:hidden">
                {filteredJobs.map((job) => {
                  const statusDot = jobStatusDot(job.status);
                  const retriesCount = Math.max(0, job.attempts - 1);
                  return (
                    <li key={job.id} className="space-y-1 border-b border-line py-3">
                      <div className="flex items-center justify-between gap-3">
                        {job.jobType === "claim_processing" ? (
                          <Link
                            to="/claims/$claimId"
                            params={{ claimId: job.targetId }}
                            className="font-mono text-meta font-semibold text-ink underline underline-offset-4 hover:text-ink-2"
                          >
                            {job.targetLabel}
                          </Link>
                        ) : (
                          <span className="font-mono text-meta font-semibold text-ink">
                            {job.targetLabel}
                          </span>
                        )}
                        <Dot
                          tone={statusDot.tone}
                          label={statusDot.label}
                          className="font-mono text-meta"
                        />
                      </div>
                      <p className="font-mono text-meta text-ink-2 tabular-nums">
                        {job.latencyMs}ms · {job.tokens} tok · {formatAmount(job.costInr, "INR")} ·{" "}
                        {retriesCount} retries
                        {job.usedFallback ? " · fallback model used" : ""}
                      </p>
                    </li>
                  );
                })}
              </ul>

              <Table aria-label="Pipeline runs" className="hidden md:table">
                <TableHeader>
                  <TableRow>
                    <TableHead>Target</TableHead>
                    <TableHead>Latency</TableHead>
                    <TableHead>Tokens</TableHead>
                    <TableHead>Cost</TableHead>
                    <TableHead>Retries</TableHead>
                    <TableHead>Status</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredJobs.map((job) => {
                    const statusDot = jobStatusDot(job.status);
                    const retriesCount = Math.max(0, job.attempts - 1);
                    return (
                      <TableRow key={job.id}>
                        <TableCell className="font-mono text-meta">
                          <div className="space-y-0.5">
                            {job.jobType === "claim_processing" ? (
                              <Link
                                to="/claims/$claimId"
                                params={{ claimId: job.targetId }}
                                className="underline underline-offset-4 hover:text-ink-2"
                              >
                                {job.targetLabel}
                              </Link>
                            ) : (
                              <div>{job.targetLabel}</div>
                            )}
                            {job.usedFallback ? (
                              <div className="text-ink-2">fallback model used</div>
                            ) : null}
                          </div>
                        </TableCell>
                        <TableCell className="font-mono text-meta tabular-nums">
                          {job.latencyMs}ms
                        </TableCell>
                        <TableCell className="font-mono text-meta tabular-nums">
                          {job.tokens}
                        </TableCell>
                        <TableCell className="font-mono text-meta tabular-nums">
                          {formatAmount(job.costInr, "INR")}
                        </TableCell>
                        <TableCell className="font-mono text-meta tabular-nums">
                          {retriesCount}
                        </TableCell>
                        <TableCell>
                          <Dot
                            tone={statusDot.tone}
                            label={statusDot.label}
                            className="font-mono text-meta"
                          />
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </>
          )
        ) : null}
      </section>
    </div>
  );
}
