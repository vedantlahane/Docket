import { zodResolver } from "@hookform/resolvers/zod";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useId, useState } from "react";
import { type FileRejection, useDropzone } from "react-dropzone";
import { Controller, useForm } from "react-hook-form";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import type { AgentStepStatus, ClaimDetail } from "@/api/schemas";
import {
  CURRENCIES,
  createSampleBatch,
  EXPENSE_CATEGORIES,
  formatFileRejectError,
  type QueuedSubmissionFile,
  SubmitFormSchema,
  type SubmitFormValues,
  useBatchClaimsQuery,
  useClaimProcessingMonitor,
  useSubmitBatchMutation,
} from "@/features/submit/useSubmit";
import { MAX_INVOICE_SIZE_BYTES } from "@/features/submit/validation";
import { useAuthStore } from "@/lib/auth";
import { env, isFlagEnabled } from "@/lib/env";
import { formatAmount, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  type DotState,
  type DotTone,
  ErrorState,
  Field,
  Hairline,
  Input,
  MockMarker,
  PageTitle,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Textarea,
  TextLink,
  useDelayedLoading,
} from "@/ui";

export interface SubmitPageProps {
  resumeClaimId?: string;
  batchIdsParam?: string;
}

type SubmitPhase = "draft" | "processing" | "done";

function parseBatchIds(batchIdsParam?: string, resumeClaimId?: string): string[] {
  const parts = (batchIdsParam ?? "")
    .split(",")
    .map((id) => id.trim())
    .filter(Boolean);
  if (resumeClaimId && !parts.includes(resumeClaimId)) {
    return [resumeClaimId, ...parts];
  }
  return parts;
}

function buildPendingQueue(allIds: string[], resumeClaimId?: string): string[] {
  if (!resumeClaimId) {
    return allIds;
  }
  const index = allIds.indexOf(resumeClaimId);
  if (index === -1) {
    return [resumeClaimId];
  }
  return allIds.slice(index);
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function mapAgentDotTone(status: AgentStepStatus): DotTone {
  switch (status) {
    case "done":
      return "low";
    case "retrying":
      return "medium";
    case "failed":
      return "high";
    default:
      return "neutral";
  }
}

function mapAgentDotState(status: AgentStepStatus): DotState {
  switch (status) {
    case "pending":
      return "empty";
    case "running":
    case "retrying":
      return "pulse";
    case "done":
    case "failed":
      return "solid";
  }
}

function getStageHeading(stage: string): string {
  switch (stage) {
    case "reading":
      return "Reading";
    case "checking":
      return "Checking";
    case "deciding":
      return "Deciding";
    case "quality_gate":
      return "Needs verification";
    case "error":
      return "Processing failed";
    default:
      return "Done";
  }
}

function isFlaggedClaim(claim: ClaimDetail): boolean {
  return (
    claim.status === "non_compliant" ||
    claim.status === "escalated" ||
    claim.status === "clarification_requested" ||
    claim.status === "needs_information" ||
    claim.status === "needs_manual_correction" ||
    claim.riskLevel === "high" ||
    claim.riskLevel === "critical"
  );
}

export function SubmitPage({ resumeClaimId, batchIdsParam }: SubmitPageProps) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const categoryId = useId();
  const currencyId = useId();
  const amountId = useId();
  const departmentId = useId();
  const noteId = useId();

  const initialAllIds = parseBatchIds(batchIdsParam, resumeClaimId);
  const initialQueueIds = buildPendingQueue(initialAllIds, resumeClaimId);

  const [phase, setPhase] = useState<SubmitPhase>(resumeClaimId ? "processing" : "draft");
  const [files, setFiles] = useState<QueuedSubmissionFile[]>([]);
  const [progressMap, setProgressMap] = useState<Record<string, number>>({});
  const [dropError, setDropError] = useState<string | null>(null);
  const [allBatchIds, setAllBatchIds] = useState<string[]>(initialAllIds);
  const [queueIds, setQueueIds] = useState<string[]>(initialQueueIds);
  const [activeQueueIndex, setActiveQueueIndex] = useState(0);

  useEffect(() => {
    if (!resumeClaimId) {
      return;
    }
    const nextAll = parseBatchIds(batchIdsParam, resumeClaimId);
    const nextQueue = buildPendingQueue(nextAll, resumeClaimId);
    setAllBatchIds(nextAll);
    setQueueIds(nextQueue);
    setActiveQueueIndex(0);
    setPhase("processing");
  }, [batchIdsParam, resumeClaimId]);

  const form = useForm<SubmitFormValues>({
    resolver: zodResolver(SubmitFormSchema),
    defaultValues: {
      category: "lodging",
      currency: "INR",
      totalAmount: "",
      department: "",
      description: "",
    },
  });

  const submitBatchMutation = useSubmitBatchMutation();

  const onDrop = (accepted: File[], rejected: FileRejection[]) => {
    setDropError(formatFileRejectError(rejected));
    if (accepted.length === 0) {
      return;
    }
    const added: QueuedSubmissionFile[] = accepted.map((file, index) => ({
      localId: `${file.name}-${Date.now()}-${index}`,
      file,
    }));
    setFiles((prev) => [...prev, ...added]);
  };

  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    onDrop,
    multiple: true,
    maxSize: MAX_INVOICE_SIZE_BYTES,
    noClick: true,
    noKeyboard: true,
    accept: {
      "application/pdf": [".pdf"],
      "image/jpeg": [".jpg", ".jpeg"],
      "image/png": [".png"],
    },
  });

  const showSampleBatch =
    isFlagEnabled(env.VITE_DEMO_MODE) ||
    isFlagEnabled(env.VITE_MOCK_MODE) ||
    isFeatureMocked("claim_submit");

  const handleLoadSampleBatch = () => {
    setDropError(null);
    setProgressMap({});
    setFiles(createSampleBatch());
    form.reset({
      category: "lodging",
      currency: "INR",
      totalAmount: "9200",
      department: "Engineering",
      description: "Client visit batch — Mumbai and Bengaluru",
    });
  };

  const handleRemoveFile = (localId: string) => {
    setFiles((prev) => prev.filter((item) => item.localId !== localId));
    setProgressMap((prev) => {
      const next = { ...prev };
      delete next[localId];
      return next;
    });
  };

  const handleSubmitForm = form.handleSubmit(async (values) => {
    if (files.length === 0) {
      setDropError("Add at least one invoice file first.");
      return;
    }
    setDropError(null);
    try {
      const result = await submitBatchMutation.mutateAsync({
        items: files,
        form: values,
        onFileProgress: (localId, pct) => {
          setProgressMap((prev) => ({ ...prev, [localId]: pct }));
        },
      });
      setAllBatchIds(result.claimIds);
      setQueueIds(result.claimIds);
      setActiveQueueIndex(0);
      setPhase("processing");
    } catch {
      // Inline ErrorState displays submitBatchMutation.error
    }
  });

  const activeClaimId = phase === "processing" ? (queueIds[activeQueueIndex] ?? null) : null;

  const { stream, retry, isStreamMocked } = useClaimProcessingMonitor({
    claimId: activeClaimId,
    enabled: phase === "processing" && Boolean(activeClaimId),
    onQualityGate: (claimId) => {
      void navigate({
        to: "/claims/$claimId/fix-fields",
        params: { claimId },
        search: { batchIds: allBatchIds.join(",") },
      });
    },
    onComplete: () => {
      if (activeQueueIndex + 1 < queueIds.length) {
        setActiveQueueIndex((prev) => prev + 1);
      } else {
        setPhase("done");
      }
    },
  });

  const batchResultsQuery = useBatchClaimsQuery(allBatchIds, phase === "done");
  const showResultsSkeleton = useDelayedLoading(batchResultsQuery.isLoading);

  const resetSubmissionFlow = () => {
    setFiles([]);
    setProgressMap({});
    setDropError(null);
    setAllBatchIds([]);
    setQueueIds([]);
    setActiveQueueIndex(0);
    setPhase("draft");
    form.reset({
      category: "lodging",
      currency: "INR",
      totalAmount: "",
      department: "",
      description: "",
    });
    void navigate({ to: "/submit", search: {} });
  };

  const flaggedClaims = (batchResultsQuery.data ?? []).filter(isFlaggedClaim);
  const firstFlagged = flaggedClaims[0];
  const isEmployee = user?.role === "employee";

  return (
    <section className="space-y-12">
      <PageTitle title="What are you sending?" isMock={isFeatureMocked("claim_submit")} />

      {phase === "draft" ? (
        <div className="space-y-8">
          <div className="space-y-3">
            <div
              {...getRootProps()}
              className={`border transition-colors duration-150 ${
                isDragActive ? "border-ink bg-paper-2" : "border-line bg-paper"
              }`}
            >
              <input {...getInputProps()} aria-label="Choose invoice files" />
              <button
                type="button"
                onClick={open}
                className={`flex w-full cursor-pointer flex-col items-start justify-center p-8 text-left focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 ${
                  files.length === 0 ? "min-h-64" : "min-h-32"
                }`}
              >
                <span className="text-lead text-ink">Drop invoices here.</span>
                <span className="mt-2 text-body text-ink-2">
                  Click or drop PDF, JPG, or PNG files (up to 10 MB each).
                </span>
              </button>
            </div>

            {showSampleBatch ? (
              <div>
                <Button type="button" variant="text" onClick={handleLoadSampleBatch}>
                  Load sample batch
                </Button>
              </div>
            ) : null}

            {dropError ? (
              <p role="alert" className="text-body text-ink">
                {dropError}
              </p>
            ) : null}
          </div>

          {files.length > 0 ? (
            <div className="space-y-8">
              <div className="space-y-3">
                <p className="font-mono text-meta text-ink-2">
                  {files.length} {files.length === 1 ? "file selected" : "files selected"}
                </p>
                <ul aria-label="Selected files" className="border-t border-line">
                  {files.map((entry) => {
                    const safeName = sanitizeFilename(entry.file.name);
                    const pct = progressMap[entry.localId];
                    return (
                      <li
                        key={entry.localId}
                        className="flex items-center justify-between gap-4 border-b border-line py-3"
                      >
                        <div className="min-w-0">
                          <p className="truncate text-body text-ink">{safeName}</p>
                          <p className="font-mono text-meta text-ink-2">
                            {formatFileSize(entry.file.size)}
                            {entry.samplePreset
                              ? ` · ${entry.samplePreset.category} · ${formatAmount(entry.samplePreset.totalAmount, entry.samplePreset.currency)}`
                              : ""}
                            {pct !== undefined ? ` · ${pct}%` : ""}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleRemoveFile(entry.localId)}
                          disabled={submitBatchMutation.isPending}
                          aria-label={`Remove ${safeName}`}
                          className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center font-mono text-body text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 disabled:text-ink-3"
                        >
                          ×
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>

              <Hairline />

              <form onSubmit={handleSubmitForm} noValidate className="space-y-6">
                <div className="grid gap-6 sm:grid-cols-2">
                  <Field
                    id={categoryId}
                    label="Category"
                    error={form.formState.errors.category?.message}
                  >
                    <Controller
                      control={form.control}
                      name="category"
                      render={({ field }) => (
                        <Select value={field.value} onValueChange={field.onChange}>
                          <SelectTrigger id={categoryId}>
                            <SelectValue placeholder="Select category" />
                          </SelectTrigger>
                          <SelectContent>
                            {EXPENSE_CATEGORIES.map((item) => (
                              <SelectItem key={item.value} value={item.value}>
                                {item.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      )}
                    />
                  </Field>

                  <Field
                    id={currencyId}
                    label="Currency"
                    error={form.formState.errors.currency?.message}
                  >
                    <Controller
                      control={form.control}
                      name="currency"
                      render={({ field }) => (
                        <Select value={field.value} onValueChange={field.onChange}>
                          <SelectTrigger id={currencyId}>
                            <SelectValue placeholder="Currency" />
                          </SelectTrigger>
                          <SelectContent>
                            {CURRENCIES.map((code) => (
                              <SelectItem key={code} value={code}>
                                {code}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      )}
                    />
                  </Field>
                </div>

                <div className="grid gap-6 sm:grid-cols-2">
                  <Field
                    id={amountId}
                    label="Claimed amount"
                    error={form.formState.errors.totalAmount?.message}
                  >
                    <Input
                      id={amountId}
                      type="number"
                      step="0.01"
                      min="1"
                      inputMode="decimal"
                      placeholder="6000"
                      className="font-mono tabular-nums"
                      aria-invalid={Boolean(form.formState.errors.totalAmount)}
                      {...form.register("totalAmount")}
                    />
                  </Field>

                  <Field
                    id={departmentId}
                    label="Department"
                    hint="Optional"
                    error={form.formState.errors.department?.message}
                  >
                    <Input
                      id={departmentId}
                      type="text"
                      placeholder="Engineering"
                      aria-invalid={Boolean(form.formState.errors.department)}
                      {...form.register("department")}
                    />
                  </Field>
                </div>

                <Field
                  id={noteId}
                  label="Optional note"
                  error={form.formState.errors.description?.message}
                >
                  <Textarea
                    id={noteId}
                    rows={3}
                    placeholder="Context for finance reviewers."
                    aria-invalid={Boolean(form.formState.errors.description)}
                    {...form.register("description")}
                  />
                </Field>

                {submitBatchMutation.isError ? (
                  <ErrorState
                    message="Could not upload your submission."
                    cause={
                      submitBatchMutation.error instanceof Error
                        ? submitBatchMutation.error.message
                        : undefined
                    }
                    requestId={
                      submitBatchMutation.error instanceof DocketApiError
                        ? submitBatchMutation.error.requestId
                        : undefined
                    }
                  />
                ) : null}

                <div className="pt-2">
                  <Button type="submit" disabled={submitBatchMutation.isPending}>
                    {submitBatchMutation.isPending ? "Sending..." : "Send"}
                  </Button>
                </div>
              </form>
            </div>
          ) : null}
        </div>
      ) : null}

      {phase === "processing" ? (
        <section
          aria-live="polite"
          aria-atomic="true"
          className="space-y-8 border-t border-line pt-8"
        >
          <div className="flex items-baseline justify-between gap-4">
            <h2 className="text-value font-semibold tracking-tight text-ink">
              {getStageHeading(stream.stage)}
            </h2>
            {isStreamMocked ? <MockMarker /> : null}
          </div>

          <ul aria-label="Audit agents" className="flex flex-wrap items-center gap-6">
            <li>
              <Dot
                tone={mapAgentDotTone(stream.agents.validation)}
                state={mapAgentDotState(stream.agents.validation)}
                label="validation"
              />
            </li>
            <li>
              <Dot
                tone={mapAgentDotTone(stream.agents.duplicate)}
                state={mapAgentDotState(stream.agents.duplicate)}
                label="duplicates"
              />
            </li>
            <li>
              <Dot
                tone={mapAgentDotTone(stream.agents.policy_rag)}
                state={mapAgentDotState(stream.agents.policy_rag)}
                label="policy"
              />
            </li>
          </ul>

          {stream.retryCount > 0 && stream.stage !== "error" ? (
            <p className="font-mono text-meta text-ink-2">
              Retrying ({stream.retryCount}/{stream.maxRetries})
            </p>
          ) : (
            <p className="text-body text-ink-2">{stream.message}</p>
          )}

          {queueIds.length > 1 ? (
            <p className="font-mono text-meta text-ink-2">
              Item {activeQueueIndex + 1} of {queueIds.length}
            </p>
          ) : null}

          {stream.usingPollingFallback && stream.stage !== "error" ? (
            <p className="font-mono text-meta text-ink-3">Polling claim status</p>
          ) : null}

          {stream.stage === "error" ? (
            <div className="space-y-4 border-t border-line pt-4">
              <p role="alert" className="text-body text-ink">
                {stream.error ?? "The audit pipeline stopped unexpectedly."}
              </p>
              <Button type="button" variant="text" onClick={retry}>
                Try again
              </Button>
            </div>
          ) : null}
        </section>
      ) : null}

      {phase === "done" ? (
        <section className="space-y-8 border-t border-line pt-8">
          {showResultsSkeleton ? (
            <div className="space-y-4">
              <Skeleton className="h-12 w-64" />
              <Skeleton className="h-5 w-80" />
            </div>
          ) : batchResultsQuery.isError ? (
            <ErrorState
              message="Processing finished, but the final status could not be loaded."
              cause={
                batchResultsQuery.error instanceof Error
                  ? batchResultsQuery.error.message
                  : undefined
              }
              requestId={
                batchResultsQuery.error instanceof DocketApiError
                  ? batchResultsQuery.error.requestId
                  : undefined
              }
              onRetry={() => void batchResultsQuery.refetch()}
            />
          ) : isEmployee ? (
            <div className="space-y-6">
              <h2 className="text-lead text-ink">
                Submitted. We&apos;ll tell you if anything&apos;s needed.
              </h2>
              <p className="font-mono text-meta text-ink-2">
                {(batchResultsQuery.data ?? []).map((claim) => claim.claimNumber).join(" · ")}
              </p>
              <div className="flex flex-wrap items-center gap-6">
                <TextLink asChild arrow="right">
                  <Link to="/inbox">Open inbox</Link>
                </TextLink>
                <Button type="button" variant="text" onClick={resetSubmissionFlow}>
                  Send another
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-6">
              <h2 className="text-value font-semibold tracking-tight text-ink">
                {flaggedClaims.length === 1
                  ? "Done. 1 needs you."
                  : flaggedClaims.length > 1
                    ? `Done. ${flaggedClaims.length} need you.`
                    : "Done. All clear."}
              </h2>
              <div className="flex flex-wrap items-center gap-6">
                {flaggedClaims.length === 1 && firstFlagged ? (
                  <TextLink asChild arrow="right">
                    <Link to="/claims/$claimId" params={{ claimId: firstFlagged.id }}>
                      Review {firstFlagged.vendorName ?? firstFlagged.claimNumber}
                    </Link>
                  </TextLink>
                ) : (
                  <TextLink asChild arrow="right">
                    <Link to="/queue">Open queue</Link>
                  </TextLink>
                )}
                <Button type="button" variant="text" onClick={resetSubmissionFlow}>
                  Send another
                </Button>
              </div>
            </div>
          )}
        </section>
      ) : null}
    </section>
  );
}
