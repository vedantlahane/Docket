import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useId, useState } from "react";
import { type FileRejection, useDropzone } from "react-dropzone";
import { Controller, useForm } from "react-hook-form";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import { orgConfigApi } from "@/api/orgConfig";
import type { AgentStepStatus, ClaimDetail, ClaimLineItemIn } from "@/api/schemas";
import { IntakeWorkspace } from "@/features/submit/IntakeWorkspace";
import {
  CURRENCIES,
  createSampleBatch,
  EXPENSE_CATEGORIES,
  type FileMetadataOverride,
  formatFileRejectError,
  type QueuedSubmissionFile,
  SubmitFormSchema,
  type SubmitFormValues,
  type SubmitUploadStageInfo,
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
  initialMode?: "guided" | "form";
  initialDraftId?: string;
}

type SubmitPhase = "draft" | "processing" | "done";

interface DraftLineItem {
  id: string;
  description: string;
  quantity: string;
  unitPrice: string;
  amount: string;
}

const DEFAULT_FORM_VALUES: SubmitFormValues = {
  category: "lodging",
  currency: "INR",
  totalAmount: "",
  subtotal: "",
  taxAmount: "",
  vendorName: "",
  invoiceNumber: "",
  invoiceDate: "",
  department: "",
  description: "",
};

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

function formatSubmitUploadLabel(info: SubmitUploadStageInfo | null): string {
  if (!info) {
    return "Preparing submission...";
  }
  const countPrefix =
    info.total && info.total > 1 && info.index ? ` (${info.index}/${info.total})` : "";
  switch (info.phase) {
    case "creating":
      return `Creating claim record${countPrefix}...`;
    case "uploading":
      return `Uploading ${info.filename ? sanitizeFilename(info.filename) : "file"}${countPrefix}${info.percent !== undefined ? ` · ${info.percent}%` : ""}...`;
    case "uploaded":
      return `Uploaded${info.filename ? ` ${sanitizeFilename(info.filename)}` : ""}${countPrefix}`;
    case "starting_audit":
      return "Uploaded · starting extraction & audit...";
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

export function SubmitPage({
  resumeClaimId,
  batchIdsParam,
  initialMode,
  initialDraftId,
}: SubmitPageProps) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const categoryId = useId();
  const currencyId = useId();
  const amountId = useId();
  const departmentId = useId();
  const noteId = useId();
  const vendorId = useId();
  const invoiceNumberId = useId();
  const invoiceDateId = useId();
  const subtotalId = useId();
  const taxId = useId();

  const initialAllIds = parseBatchIds(batchIdsParam, resumeClaimId);
  const initialQueueIds = buildPendingQueue(initialAllIds, resumeClaimId);
  const isMockSubmit = isFeatureMocked("claim_submit");

  const [workspaceMode, setWorkspaceMode] = useState<"guided" | "form">(
    resumeClaimId ? "form" : (initialMode ?? (isMockSubmit ? "form" : "guided")),
  );
  const [guidedDraftId, setGuidedDraftId] = useState<string | undefined>(initialDraftId);
  const [phase, setPhase] = useState<SubmitPhase>(resumeClaimId ? "processing" : "draft");
  const orgCategoriesQuery = useQuery({
    queryKey: ["org", "categories", "active"],
    enabled: !isMockSubmit,
    queryFn: async () => {
      const rows = await orgConfigApi.listCategories();
      return rows.filter((c) => c.is_active);
    },
    staleTime: 60_000,
  });
  const categoryOptions =
    orgCategoriesQuery.data && orgCategoriesQuery.data.length > 0
      ? orgCategoriesQuery.data.map((cat) => ({ value: cat.code, label: cat.label }))
      : EXPENSE_CATEGORIES;
  const [files, setFiles] = useState<QueuedSubmissionFile[]>([]);
  const [submissionMode, setSubmissionMode] = useState<"separate" | "single_claim">("separate");
  const [showInvoiceDetails, setShowInvoiceDetails] = useState(false);
  const [expandedOverrideId, setExpandedOverrideId] = useState<string | null>(null);
  const [lineItems, setLineItems] = useState<DraftLineItem[]>([]);
  const [progressMap, setProgressMap] = useState<Record<string, number>>({});
  const [uploadStageInfo, setUploadStageInfo] = useState<SubmitUploadStageInfo | null>(null);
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
    defaultValues: DEFAULT_FORM_VALUES,
  });

  const submitBatchMutation = useSubmitBatchMutation();

  const [filePreviews, setFilePreviews] = useState<Record<string, string>>({});

  useEffect(() => {
    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
      return;
    }
    const created: string[] = [];
    const next: Record<string, string> = {};
    for (const entry of files) {
      if (!entry.samplePreset && entry.file.type.startsWith("image/") && entry.file.size > 0) {
        const url = URL.createObjectURL(entry.file);
        next[entry.localId] = url;
        created.push(url);
      }
    }
    setFilePreviews(next);
    return () => {
      for (const url of created) {
        URL.revokeObjectURL?.(url);
      }
    };
  }, [files]);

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
    setSubmissionMode("separate");
    setExpandedOverrideId(null);
    setLineItems([]);
    setFiles(createSampleBatch());
    form.reset({
      ...DEFAULT_FORM_VALUES,
      category: "lodging",
      currency: "INR",
      totalAmount: "9200",
      department: "Engineering",
      description: "Client visit batch — Mumbai and Bengaluru",
    });
  };

  const handleRemoveFile = (localId: string) => {
    setFiles((prev) => prev.filter((item) => item.localId !== localId));
    if (expandedOverrideId === localId) {
      setExpandedOverrideId(null);
    }
    setProgressMap((prev) => {
      const next = { ...prev };
      delete next[localId];
      return next;
    });
  };

  const updateFileOverride = (localId: string, patch: Partial<FileMetadataOverride>) => {
    setFiles((prev) =>
      prev.map((entry) =>
        entry.localId === localId ? { ...entry, override: { ...entry.override, ...patch } } : entry,
      ),
    );
  };

  const handleAddLineItem = () => {
    setLineItems((prev) => [
      ...prev,
      {
        id: `li-${Date.now()}-${prev.length}`,
        description: "",
        quantity: "1",
        unitPrice: "",
        amount: "",
      },
    ]);
  };

  const handleUpdateLineItem = (
    id: string,
    field: keyof Omit<DraftLineItem, "id">,
    value: string,
  ) => {
    setLineItems((prev) =>
      prev.map((item) => {
        if (item.id !== id) return item;
        const next = { ...item, [field]: value };
        if (field === "quantity" || field === "unitPrice") {
          const qty = Number(next.quantity);
          const unit = Number(next.unitPrice);
          if (
            Number.isFinite(qty) &&
            qty > 0 &&
            Number.isFinite(unit) &&
            unit >= 0 &&
            next.unitPrice.trim() !== ""
          ) {
            next.amount = (Math.round(qty * unit * 100) / 100).toString();
          }
        }
        return next;
      }),
    );
  };

  const handleRemoveLineItem = (id: string) => {
    setLineItems((prev) => prev.filter((item) => item.id !== id));
  };

  const parsedLineItems: ClaimLineItemIn[] = lineItems
    .map((item) => {
      const description = item.description.trim();
      const amount = Number(item.amount);
      if (!description || !Number.isFinite(amount) || amount < 0) {
        return null;
      }
      const qty = Number(item.quantity);
      const safeQty = Number.isFinite(qty) && qty > 0 ? qty : 1;
      const unitPrice = Number(item.unitPrice);
      const safeUnitPrice =
        Number.isFinite(unitPrice) && unitPrice >= 0
          ? unitPrice
          : Math.round((amount / safeQty) * 100) / 100;
      return {
        description,
        quantity: safeQty,
        unitPrice: safeUnitPrice,
        amount,
      };
    })
    .filter((item): item is ClaimLineItemIn => item !== null);

  const handleSubmitForm = form.handleSubmit(async (values) => {
    if (files.length === 0) {
      setDropError("Add at least one invoice file first.");
      return;
    }
    setDropError(null);
    setUploadStageInfo(null);
    const hasSamplePreset = files.some((entry) => Boolean(entry.samplePreset));
    const effectiveMode = files.length > 1 && !hasSamplePreset ? submissionMode : "separate";
    try {
      const result = await submitBatchMutation.mutateAsync({
        items: files,
        form: values,
        submissionMode: effectiveMode,
        lineItems:
          files.length === 1 || effectiveMode === "single_claim" ? parsedLineItems : undefined,
        onFileProgress: (localId, pct) => {
          setProgressMap((prev) => ({ ...prev, [localId]: pct }));
        },
        onStageChange: (info) => {
          setUploadStageInfo(info);
        },
      });
      setAllBatchIds(result.claimIds);
      setQueueIds(result.claimIds);
      setActiveQueueIndex(0);
      setPhase("processing");
    } catch {
      // Inline ErrorState displays submitBatchMutation.error
    } finally {
      setUploadStageInfo(null);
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
    setSubmissionMode("separate");
    setShowInvoiceDetails(false);
    setExpandedOverrideId(null);
    setLineItems([]);
    setProgressMap({});
    setDropError(null);
    setAllBatchIds([]);
    setQueueIds([]);
    setActiveQueueIndex(0);
    setPhase("draft");
    form.reset(DEFAULT_FORM_VALUES);
    void navigate({ to: "/submit", search: {} });
  };

  const hasSampleBatch = files.some((entry) => Boolean(entry.samplePreset));
  const supportsSingleClaimDetails =
    files.length === 1 ||
    (files.length > 1 && !hasSampleBatch && submissionMode === "single_claim");
  const watchedCurrency = form.watch("currency");
  const watchedTotal = Number(form.watch("totalAmount"));
  const watchedSubtotal = Number(form.watch("subtotal"));
  const watchedTax = Number(form.watch("taxAmount"));
  const hasSubtotalOrTax =
    (form.watch("subtotal") ?? "").trim() !== "" || (form.watch("taxAmount") ?? "").trim() !== "";
  const arithmeticSum =
    (Number.isFinite(watchedSubtotal) ? watchedSubtotal : 0) +
    (Number.isFinite(watchedTax) ? watchedTax : 0);
  const arithmeticMismatch =
    supportsSingleClaimDetails &&
    hasSubtotalOrTax &&
    Number.isFinite(watchedTotal) &&
    watchedTotal > 0 &&
    Math.abs(arithmeticSum - watchedTotal) > 0.01;

  const flaggedClaims = (batchResultsQuery.data ?? []).filter(isFlaggedClaim);
  const firstFlagged = flaggedClaims[0];
  const isEmployee = user?.role === "employee";

  const handlePasteFiles = (event: React.ClipboardEvent<HTMLDivElement>) => {
    const pastedFiles = Array.from(event.clipboardData?.files ?? []);
    if (pastedFiles.length === 0) {
      return;
    }
    const allowed: File[] = [];
    let pasteError: string | null = null;
    for (const file of pastedFiles) {
      const okType =
        file.type === "application/pdf" || file.type === "image/jpeg" || file.type === "image/png";
      if (!okType) {
        pasteError ??= `${file.name} was rejected. Only PDF, JPG, and PNG files are accepted.`;
      } else if (file.size > MAX_INVOICE_SIZE_BYTES) {
        pasteError ??= `${file.name} exceeds the 10 MB limit.`;
      } else {
        allowed.push(file);
      }
    }
    setDropError(pasteError);
    if (allowed.length > 0) {
      const added: QueuedSubmissionFile[] = allowed.map((file, index) => ({
        localId: `${file.name}-${Date.now()}-${index}`,
        file,
      }));
      setFiles((prev) => [...prev, ...added]);
    }
  };

  return (
    <section
      className="space-y-8"
      onPaste={phase === "draft" && workspaceMode === "form" ? handlePasteFiles : undefined}
    >
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-5">
        <PageTitle title="What are you sending?" isMock={isFeatureMocked("claim_submit")} />
        {phase === "draft" && !isMockSubmit ? (
          <fieldset className="inline-flex border border-line bg-paper p-0">
            <legend className="sr-only">Submission experience mode</legend>
            <button
              type="button"
              onClick={() => setWorkspaceMode("guided")}
              aria-pressed={workspaceMode === "guided"}
              className={`min-h-9 cursor-pointer px-3.5 font-mono text-meta transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                workspaceMode === "guided"
                  ? "bg-ink text-paper"
                  : "bg-paper text-ink-2 hover:text-ink"
              }`}
            >
              Guided intake
            </button>
            <button
              type="button"
              onClick={() => setWorkspaceMode("form")}
              aria-pressed={workspaceMode === "form"}
              className={`min-h-9 cursor-pointer border-l border-line px-3.5 font-mono text-meta transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                workspaceMode === "form"
                  ? "bg-ink text-paper"
                  : "bg-paper text-ink-2 hover:text-ink"
              }`}
            >
              Form & batch
            </button>
          </fieldset>
        ) : null}
      </div>

      {phase === "draft" && workspaceMode === "guided" ? (
        <IntakeWorkspace
          initialDraftId={guidedDraftId}
          onDraftChange={setGuidedDraftId}
          onSubmitted={(claimId) => {
            setGuidedDraftId(undefined);
            setAllBatchIds([claimId]);
            setQueueIds([claimId]);
            setActiveQueueIndex(0);
            setPhase("processing");
          }}
        />
      ) : null}

      {phase === "draft" && workspaceMode === "form" ? (
        <div className="space-y-8">
          <div className="space-y-3">
            <div
              {...getRootProps()}
              className={`border border-dashed transition-colors duration-150 ${
                isDragActive
                  ? "border-ink bg-paper-2"
                  : "border-ink-3/60 bg-paper hover:border-ink-2 hover:bg-paper-2/40"
              }`}
            >
              <input {...getInputProps()} aria-label="Choose invoice files" />
              <button
                type="button"
                onClick={open}
                className={`flex w-full cursor-pointer flex-col items-start justify-center p-8 text-left focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 ${
                  files.length === 0 ? "min-h-60" : "min-h-32"
                }`}
              >
                <span className="mb-3 inline-flex size-8 items-center justify-center border border-line bg-paper-2 font-mono text-body text-ink">
                  ↑
                </span>
                <span className="text-lead text-ink">Drop invoices here.</span>
                <span className="mt-2 text-body text-ink-2">
                  Click, drop, or paste PDF, JPG, or PNG files (up to 10 MB each).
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
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="font-mono text-meta text-ink-2">
                    {files.length} {files.length === 1 ? "file selected" : "files selected"}
                  </p>
                  {files.length > 1 && !hasSampleBatch ? (
                    <fieldset className="inline-flex border border-line p-0">
                      <legend className="sr-only">Multi-file submission mode</legend>
                      <button
                        type="button"
                        onClick={() => setSubmissionMode("separate")}
                        aria-pressed={submissionMode === "separate"}
                        className={`min-h-11 px-3 font-mono text-meta transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                          submissionMode === "separate"
                            ? "bg-ink text-paper"
                            : "bg-paper text-ink-2 hover:text-ink"
                        }`}
                      >
                        Separate claims
                      </button>
                      <button
                        type="button"
                        onClick={() => setSubmissionMode("single_claim")}
                        aria-pressed={submissionMode === "single_claim"}
                        className={`min-h-11 border-l border-line px-3 font-mono text-meta transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                          submissionMode === "single_claim"
                            ? "bg-ink text-paper"
                            : "bg-paper text-ink-2 hover:text-ink"
                        }`}
                      >
                        One claim + supporting docs
                      </button>
                    </fieldset>
                  ) : null}
                </div>
                <ul aria-label="Selected files" className="border-t border-line">
                  {files.map((entry, idx) => {
                    const safeName = sanitizeFilename(entry.file.name);
                    const pct = progressMap[entry.localId];
                    const canOverride =
                      !entry.samplePreset && files.length > 1 && submissionMode === "separate";
                    const isOverrideOpen = canOverride && expandedOverrideId === entry.localId;
                    const previewUrl = filePreviews[entry.localId];
                    const isPdf = entry.file.type === "application/pdf";
                    return (
                      <li key={entry.localId} className="border-b border-line py-3">
                        <div className="flex items-center justify-between gap-4">
                          <div className="flex min-w-0 items-center gap-3">
                            {previewUrl ? (
                              <img
                                src={previewUrl}
                                alt=""
                                className="h-11 w-9 shrink-0 border border-line bg-paper-2 object-cover"
                              />
                            ) : (
                              <span
                                aria-hidden="true"
                                className="inline-flex h-11 w-9 shrink-0 items-center justify-center border border-line bg-paper-2 font-mono text-[11px] uppercase text-ink-2"
                              >
                                {isPdf ? "PDF" : "IMG"}
                              </span>
                            )}
                            <div className="min-w-0">
                              <p className="truncate text-body text-ink">{safeName}</p>
                              <p className="font-mono text-meta text-ink-2">
                                {formatFileSize(entry.file.size)}
                                {submissionMode === "single_claim" && files.length > 1
                                  ? idx === 0
                                    ? " · primary invoice"
                                    : " · supporting doc"
                                  : ""}
                                {entry.samplePreset
                                  ? ` · ${entry.samplePreset.category} · ${formatAmount(entry.samplePreset.totalAmount, entry.samplePreset.currency)}`
                                  : ""}
                                {!entry.samplePreset && entry.override?.category
                                  ? ` · ${entry.override.category}`
                                  : ""}
                                {!entry.samplePreset && entry.override?.totalAmount
                                  ? ` · ${entry.override.totalAmount} ${watchedCurrency}`
                                  : ""}
                                {pct !== undefined
                                  ? pct >= 100
                                    ? " · Uploaded (100%)"
                                    : ` · Uploading ${pct}%`
                                  : ""}
                              </p>
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            {canOverride ? (
                              <Button
                                type="button"
                                variant="text"
                                size="compact"
                                onClick={() =>
                                  setExpandedOverrideId((prev) =>
                                    prev === entry.localId ? null : entry.localId,
                                  )
                                }
                              >
                                {isOverrideOpen ? "Hide details" : "Per-file details"}
                              </Button>
                            ) : null}
                            <button
                              type="button"
                              onClick={() => handleRemoveFile(entry.localId)}
                              disabled={submitBatchMutation.isPending}
                              aria-label={`Remove ${safeName}`}
                              className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center font-mono text-body text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 disabled:text-ink-3"
                            >
                              ×
                            </button>
                          </div>
                        </div>
                        {pct !== undefined ? (
                          <div className="mt-2 h-0.5 w-full bg-line" aria-hidden="true">
                            <div
                              className="h-full bg-ink transition-[width] duration-150"
                              style={{ width: `${Math.max(0, Math.min(100, pct))}%` }}
                            />
                          </div>
                        ) : null}
                        {isOverrideOpen ? (
                          <div className="mt-3 grid gap-3 border-t border-line pt-3 sm:grid-cols-2">
                            <Field id={`override-cat-${entry.localId}`} label="File category">
                              <Select
                                value={entry.override?.category ?? ""}
                                onValueChange={(value) =>
                                  updateFileOverride(entry.localId, { category: value })
                                }
                              >
                                <SelectTrigger id={`override-cat-${entry.localId}`}>
                                  <SelectValue placeholder="Use form category" />
                                </SelectTrigger>
                                <SelectContent>
                                  {categoryOptions.map((item) => (
                                    <SelectItem key={item.value} value={item.value}>
                                      {item.label}
                                    </SelectItem>
                                  ))}
                                </SelectContent>
                              </Select>
                            </Field>
                            <Field id={`override-amt-${entry.localId}`} label="File amount">
                              <Input
                                id={`override-amt-${entry.localId}`}
                                type="number"
                                step="0.01"
                                min="1"
                                placeholder="Use form total"
                                className="font-mono tabular-nums"
                                value={entry.override?.totalAmount ?? ""}
                                onChange={(e) =>
                                  updateFileOverride(entry.localId, {
                                    totalAmount: e.target.value,
                                  })
                                }
                              />
                            </Field>
                            <Field id={`override-vendor-${entry.localId}`} label="Vendor">
                              <Input
                                id={`override-vendor-${entry.localId}`}
                                type="text"
                                placeholder="Optional vendor override"
                                value={entry.override?.vendorName ?? ""}
                                onChange={(e) =>
                                  updateFileOverride(entry.localId, {
                                    vendorName: e.target.value,
                                  })
                                }
                              />
                            </Field>
                            <Field id={`override-date-${entry.localId}`} label="Invoice date">
                              <Input
                                id={`override-date-${entry.localId}`}
                                type="date"
                                value={entry.override?.invoiceDate ?? ""}
                                onChange={(e) =>
                                  updateFileOverride(entry.localId, {
                                    invoiceDate: e.target.value,
                                  })
                                }
                              />
                            </Field>
                          </div>
                        ) : null}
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
                            {categoryOptions.map((item) => (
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
                    hint={
                      files.length > 1 && submissionMode === "separate" && !hasSampleBatch
                        ? "Default amount unless overridden per file."
                        : undefined
                    }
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

                <div className="space-y-4">
                  <Button
                    type="button"
                    variant="text"
                    size="compact"
                    onClick={() => setShowInvoiceDetails((prev) => !prev)}
                  >
                    {showInvoiceDetails
                      ? "Hide invoice details & line items"
                      : "Add invoice details & line items"}
                  </Button>

                  {showInvoiceDetails ? (
                    <div className="space-y-6 border-t border-line pt-6">
                      <div className="grid gap-6 sm:grid-cols-3">
                        <Field
                          id={vendorId}
                          label="Vendor name"
                          error={form.formState.errors.vendorName?.message}
                        >
                          <Input
                            id={vendorId}
                            type="text"
                            placeholder="Oberoi Hotels"
                            {...form.register("vendorName")}
                          />
                        </Field>
                        <Field
                          id={invoiceNumberId}
                          label="Invoice number"
                          error={form.formState.errors.invoiceNumber?.message}
                        >
                          <Input
                            id={invoiceNumberId}
                            type="text"
                            placeholder="INV-2026-104"
                            className="font-mono"
                            {...form.register("invoiceNumber")}
                          />
                        </Field>
                        <Field
                          id={invoiceDateId}
                          label="Invoice date"
                          error={form.formState.errors.invoiceDate?.message}
                        >
                          <Input id={invoiceDateId} type="date" {...form.register("invoiceDate")} />
                        </Field>
                      </div>

                      {supportsSingleClaimDetails ? (
                        <>
                          <div className="grid gap-6 sm:grid-cols-2">
                            <Field
                              id={subtotalId}
                              label="Subtotal"
                              hint="Optional — defaults from total"
                            >
                              <Input
                                id={subtotalId}
                                type="number"
                                step="0.01"
                                min="0"
                                inputMode="decimal"
                                placeholder="5400"
                                className="font-mono tabular-nums"
                                {...form.register("subtotal")}
                              />
                            </Field>
                            <Field id={taxId} label="Tax amount" hint="Optional">
                              <Input
                                id={taxId}
                                type="number"
                                step="0.01"
                                min="0"
                                inputMode="decimal"
                                placeholder="600"
                                className="font-mono tabular-nums"
                                {...form.register("taxAmount")}
                              />
                            </Field>
                          </div>

                          {arithmeticMismatch ? (
                            <p
                              role="status"
                              className="border-l-2 border-ink bg-highlighter px-3 py-2 font-mono text-meta text-ink"
                            >
                              Subtotal + tax ({formatAmount(arithmeticSum, watchedCurrency)})
                              differs from claimed amount (
                              {formatAmount(watchedTotal, watchedCurrency)}).
                            </p>
                          ) : null}

                          <div className="space-y-3">
                            <div className="flex items-center justify-between gap-4">
                              <span className="font-mono text-meta text-ink-2">
                                Line items ({lineItems.length})
                              </span>
                              <Button
                                type="button"
                                variant="outline"
                                size="compact"
                                onClick={handleAddLineItem}
                              >
                                Add line item
                              </Button>
                            </div>
                            {lineItems.length > 0 ? (
                              <ul className="space-y-3 border-t border-line pt-3">
                                {lineItems.map((item, idx) => (
                                  <li
                                    key={item.id}
                                    className="grid gap-3 border-b border-line pb-3 sm:grid-cols-12 sm:items-end"
                                  >
                                    <div className="sm:col-span-5">
                                      <Field
                                        id={`li-desc-${item.id}`}
                                        label={`Item ${idx + 1} description`}
                                      >
                                        <Input
                                          id={`li-desc-${item.id}`}
                                          type="text"
                                          placeholder="Room charge"
                                          value={item.description}
                                          onChange={(e) =>
                                            handleUpdateLineItem(
                                              item.id,
                                              "description",
                                              e.target.value,
                                            )
                                          }
                                        />
                                      </Field>
                                    </div>
                                    <div className="sm:col-span-2">
                                      <Field id={`li-qty-${item.id}`} label="Qty">
                                        <Input
                                          id={`li-qty-${item.id}`}
                                          type="number"
                                          min="1"
                                          step="1"
                                          className="font-mono tabular-nums"
                                          value={item.quantity}
                                          onChange={(e) =>
                                            handleUpdateLineItem(
                                              item.id,
                                              "quantity",
                                              e.target.value,
                                            )
                                          }
                                        />
                                      </Field>
                                    </div>
                                    <div className="sm:col-span-2">
                                      <Field id={`li-unit-${item.id}`} label="Unit">
                                        <Input
                                          id={`li-unit-${item.id}`}
                                          type="number"
                                          min="0"
                                          step="0.01"
                                          className="font-mono tabular-nums"
                                          value={item.unitPrice}
                                          onChange={(e) =>
                                            handleUpdateLineItem(
                                              item.id,
                                              "unitPrice",
                                              e.target.value,
                                            )
                                          }
                                        />
                                      </Field>
                                    </div>
                                    <div className="sm:col-span-2">
                                      <Field id={`li-amt-${item.id}`} label="Amount">
                                        <Input
                                          id={`li-amt-${item.id}`}
                                          type="number"
                                          min="0"
                                          step="0.01"
                                          className="font-mono tabular-nums"
                                          value={item.amount}
                                          onChange={(e) =>
                                            handleUpdateLineItem(item.id, "amount", e.target.value)
                                          }
                                        />
                                      </Field>
                                    </div>
                                    <div className="flex justify-end sm:col-span-1">
                                      <button
                                        type="button"
                                        onClick={() => handleRemoveLineItem(item.id)}
                                        aria-label={`Remove line item ${idx + 1}`}
                                        className="inline-flex min-h-11 min-w-11 items-center justify-center font-mono text-body text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink"
                                      >
                                        ×
                                      </button>
                                    </div>
                                  </li>
                                ))}
                              </ul>
                            ) : null}
                          </div>
                        </>
                      ) : (
                        <p className="font-mono text-meta text-ink-2">
                          Subtotal, tax, and line items apply when submitting a single claim. Use
                          &ldquo;Per-file details&rdquo; above to override individual claims.
                        </p>
                      )}
                    </div>
                  ) : null}
                </div>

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

                {submitBatchMutation.isPending ? (
                  <div
                    role="status"
                    aria-live="polite"
                    className="border border-line bg-paper-2 px-3 py-2"
                  >
                    <Dot
                      tone="medium"
                      state="pulse"
                      label={formatSubmitUploadLabel(uploadStageInfo)}
                      className="font-mono text-meta"
                    />
                  </div>
                ) : null}

                <div className="pt-2">
                  <Button type="submit" disabled={submitBatchMutation.isPending}>
                    {submitBatchMutation.isPending
                      ? uploadStageInfo?.phase === "uploading"
                        ? `Uploading (${uploadStageInfo.percent ?? 0}%)...`
                        : uploadStageInfo?.phase === "uploaded" ||
                            uploadStageInfo?.phase === "starting_audit"
                          ? "Uploaded · starting audit..."
                          : "Sending..."
                      : "Send"}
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

          <ol
            aria-label="Submission stages"
            className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line pb-4"
          >
            <li>
              <Dot tone="low" state="solid" label="1. Uploaded" className="font-mono text-meta" />
            </li>
            <li>
              <Dot
                tone={
                  stream.stage === "error" ? "high" : stream.stage === "reading" ? "medium" : "low"
                }
                state={
                  stream.stage === "error"
                    ? "solid"
                    : stream.stage === "reading"
                      ? "pulse"
                      : "solid"
                }
                label="2. Extracting"
                className="font-mono text-meta"
              />
            </li>
            <li>
              <Dot
                tone={
                  stream.stage === "reading"
                    ? "neutral"
                    : stream.stage === "checking"
                      ? "medium"
                      : stream.stage === "error"
                        ? "high"
                        : "low"
                }
                state={
                  stream.stage === "reading"
                    ? "empty"
                    : stream.stage === "checking"
                      ? "pulse"
                      : "solid"
                }
                label="3. Rule & duplicate checks"
                className="font-mono text-meta"
              />
            </li>
            <li>
              <Dot
                tone={
                  stream.stage === "deciding"
                    ? "medium"
                    : stream.stage === "done" || stream.stage === "quality_gate"
                      ? "low"
                      : "neutral"
                }
                state={
                  stream.stage === "deciding"
                    ? "pulse"
                    : stream.stage === "done" || stream.stage === "quality_gate"
                      ? "solid"
                      : "empty"
                }
                label="4. Final decision"
                className="font-mono text-meta"
              />
            </li>
          </ol>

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
                  <Link to="/claims">View my claims</Link>
                </TextLink>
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
