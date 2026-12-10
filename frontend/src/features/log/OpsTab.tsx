import { Link } from "@tanstack/react-router";
import { DocketApiError } from "@/api/client";
import type { AgentType, Job } from "@/api/schemas";
import {
  useFailureSimulationQuery,
  useOpsJobsQuery,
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
  const retryMutation = useRetryJobMutation();
  const setSimMutation = useSetFailureSimulationMutation();

  const isLoading = jobsQuery.isLoading || simQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  const jobs = jobsQuery.data ?? [];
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

  return (
    <div className="space-y-10">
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
              <SelectTrigger id="ops-sim-agent" className="w-44 font-mono text-meta">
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
        <h2
          id="ops-runs-heading"
          className="font-mono text-meta uppercase tracking-wider text-ink-2"
        >
          Runs
        </h2>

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
          jobs.length === 0 ? (
            <Empty message="No job runs recorded yet." />
          ) : (
            <>
              <ul aria-label="Pipeline runs" className="border-t border-line md:hidden">
                {jobs.map((job) => {
                  const statusDot = jobStatusDot(job.status);
                  const retriesCount = Math.max(0, job.attempts - 1);
                  return (
                    <li key={job.id} className="space-y-1 border-b border-line py-3">
                      <div className="flex items-center justify-between gap-3">
                        <span className="font-mono text-meta font-semibold text-ink">
                          {job.targetLabel}
                        </span>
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
                  {jobs.map((job) => {
                    const statusDot = jobStatusDot(job.status);
                    const retriesCount = Math.max(0, job.attempts - 1);
                    return (
                      <TableRow key={job.id}>
                        <TableCell className="font-mono text-meta">
                          <div className="space-y-0.5">
                            <div>{job.targetLabel}</div>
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
