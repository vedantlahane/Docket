import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { z } from "zod";
import { docketPorts } from "@/api";
import { isFeatureMocked } from "@/api/features";
import type {
  AgentStepStatus,
  ClaimDetail,
  ClaimLineItemIn,
  ProcessingStatusEvent,
} from "@/api/schemas";
import { formatFileRejectError } from "@/features/submit/validation";

export const EXPENSE_CATEGORIES = [
  { value: "travel", label: "Travel" },
  { value: "lodging", label: "Lodging" },
  { value: "meals", label: "Meals" },
  { value: "airfare", label: "Airfare" },
  { value: "ground_transport", label: "Ground transport" },
  { value: "software", label: "Software" },
  { value: "office_supplies", label: "Office supplies" },
  { value: "client_entertainment", label: "Client entertainment" },
  { value: "training", label: "Training" },
  { value: "other", label: "Other" },
] as const;

export const CURRENCIES = ["INR", "USD", "EUR", "GBP"] as const;

export const SubmitFormSchema = z.object({
  category: z.string().min(1, "Select a category."),
  currency: z.enum(CURRENCIES),
  totalAmount: z
    .string()
    .trim()
    .refine((raw) => {
      const value = Number(raw);
      return Number.isFinite(value) && value > 0;
    }, "Enter an amount greater than zero."),
  subtotal: z.string().optional(),
  taxAmount: z.string().optional(),
  vendorName: z.string().max(200, "Keep vendor name under 200 characters.").optional(),
  invoiceNumber: z.string().max(100, "Keep invoice number under 100 characters.").optional(),
  invoiceDate: z.string().optional(),
  department: z.string().max(80, "Keep department under 80 characters.").optional(),
  description: z.string().max(1000, "Keep note under 1000 characters.").optional(),
});

export type SubmitFormValues = z.infer<typeof SubmitFormSchema>;

export interface FileMetadataOverride {
  category?: string;
  totalAmount?: string;
  vendorName?: string;
  invoiceDate?: string;
}

interface SamplePreset {
  category: string;
  currency: (typeof CURRENCIES)[number];
  totalAmount: number;
  department: string;
  description: string;
}

export interface QueuedSubmissionFile {
  localId: string;
  file: File;
  samplePreset?: SamplePreset;
  override?: FileMetadataOverride;
}

export function createSampleBatch(): QueuedSubmissionFile[] {
  const flightPdf = new File(
    ["%PDF-1.4\n% Docket sample IndiGo travel invoice INR 2400\n"],
    "indigo-airlines-invoice.pdf",
    { type: "application/pdf" },
  );
  const messyHotelPng = new File(
    ["\x89PNG\r\n\x1a\n Docket sample low-ocr Oberoi lodging receipt INR 9200"],
    "grand-oberoi-blurry-scan.png",
    { type: "image/png" },
  );
  const coffeeJpg = new File(
    ["\xff\xd8\xff\xe0 Docket sample Blue Tokai meal receipt INR 650"],
    "blue-tokai-receipt.jpg",
    { type: "image/jpeg" },
  );

  return [
    {
      localId: `sample-flight-${Date.now()}`,
      file: flightPdf,
      samplePreset: {
        category: "travel",
        currency: "INR",
        totalAmount: 2400,
        department: "Engineering",
        description: "Bengaluru round-trip airfare",
      },
    },
    {
      localId: `sample-hotel-${Date.now() + 1}`,
      file: messyHotelPng,
      samplePreset: {
        category: "lodging",
        currency: "INR",
        totalAmount: 9200,
        department: "Engineering",
        description: "Client visit overnight stay",
      },
    },
    {
      localId: `sample-meal-${Date.now() + 2}`,
      file: coffeeJpg,
      samplePreset: {
        category: "meals",
        currency: "INR",
        totalAmount: 650,
        department: "Engineering",
        description: "Working breakfast",
      },
    },
  ];
}

export { formatFileRejectError };

export interface SubmitUploadStageInfo {
  phase: "creating" | "uploading" | "uploaded" | "starting_audit";
  filename?: string;
  index?: number;
  total?: number;
  percent?: number;
}

interface SubmitBatchPayload {
  items: QueuedSubmissionFile[];
  form: SubmitFormValues;
  submissionMode?: "separate" | "single_claim";
  lineItems?: ClaimLineItemIn[];
  onFileProgress: (localId: string, progress: number) => void;
  onStageChange?: (info: SubmitUploadStageInfo) => void;
}

function resolveSubtotalAndTax(
  totalAmount: number,
  rawSubtotal?: string,
  rawTax?: string,
): { subtotal: number; taxAmount: number } {
  const parsedSub = rawSubtotal?.trim() ? Number(rawSubtotal) : Number.NaN;
  const parsedTax = rawTax?.trim() ? Number(rawTax) : Number.NaN;
  if (
    Number.isFinite(parsedSub) &&
    parsedSub >= 0 &&
    Number.isFinite(parsedTax) &&
    parsedTax >= 0
  ) {
    return {
      subtotal: Math.round(parsedSub * 100) / 100,
      taxAmount: Math.round(parsedTax * 100) / 100,
    };
  }
  const subtotal = Math.round((totalAmount / 1.18) * 100) / 100;
  const taxAmount = Math.round((totalAmount - subtotal) * 100) / 100;
  return { subtotal, taxAmount };
}

export function useSubmitBatchMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      items,
      form,
      submissionMode = "separate",
      lineItems,
      onFileProgress,
      onStageChange,
    }: SubmitBatchPayload) => {
      const formAmount = Number(form.totalAmount);
      const createdClaims: ClaimDetail[] = [];

      if (submissionMode === "single_claim" && items.length > 0) {
        const primary = items[0];
        if (!primary) {
          throw new Error("At least one file is required.");
        }
        onFileProgress(primary.localId, 5);
        onStageChange?.({
          phase: "creating",
          filename: primary.file.name,
          index: 1,
          total: items.length,
        });
        const { subtotal, taxAmount } = resolveSubtotalAndTax(
          formAmount,
          form.subtotal,
          form.taxAmount,
        );
        const created = await docketPorts.claims.submit({
          vendorName: form.vendorName?.trim() || undefined,
          invoiceNumber: form.invoiceNumber?.trim() || undefined,
          invoiceDate: form.invoiceDate?.trim() || undefined,
          category: form.category,
          currency: form.currency,
          subtotal,
          taxAmount,
          totalAmount: formAmount,
          department: form.department?.trim() || undefined,
          description: form.description?.trim() || undefined,
          lineItems: lineItems && lineItems.length > 0 ? lineItems : undefined,
          enqueueProcessing: false,
        });

        for (let i = 0; i < items.length; i += 1) {
          const entry = items[i];
          if (!entry) continue;
          const docType = i === 0 ? "invoice" : "supporting";
          onStageChange?.({
            phase: "uploading",
            filename: entry.file.name,
            index: i + 1,
            total: items.length,
            percent: 0,
          });
          await docketPorts.claims.uploadDocument(created.id, entry.file, docType, (pct) => {
            onFileProgress(entry.localId, pct);
            onStageChange?.({
              phase: "uploading",
              filename: entry.file.name,
              index: i + 1,
              total: items.length,
              percent: pct,
            });
          });
          onFileProgress(entry.localId, 100);
          onStageChange?.({
            phase: "uploaded",
            filename: entry.file.name,
            index: i + 1,
            total: items.length,
            percent: 100,
          });
        }
        createdClaims.push(created);
      } else {
        for (let idx = 0; idx < items.length; idx += 1) {
          const item = items[idx];
          if (!item) continue;
          onFileProgress(item.localId, 5);
          onStageChange?.({
            phase: "creating",
            filename: item.file.name,
            index: idx + 1,
            total: items.length,
          });
          const overrideAmount = item.override?.totalAmount?.trim()
            ? Number(item.override.totalAmount)
            : Number.NaN;
          const totalAmount = item.samplePreset
            ? item.samplePreset.totalAmount
            : Number.isFinite(overrideAmount) && overrideAmount > 0
              ? overrideAmount
              : formAmount;
          const category = item.samplePreset
            ? item.samplePreset.category
            : item.override?.category?.trim() || form.category;
          const currency = item.samplePreset ? item.samplePreset.currency : form.currency;
          const department = item.samplePreset
            ? item.samplePreset.department
            : form.department?.trim() || undefined;
          const description = item.samplePreset
            ? item.samplePreset.description
            : form.description?.trim() || undefined;
          const vendorName = item.samplePreset
            ? undefined
            : item.override?.vendorName?.trim() || form.vendorName?.trim() || undefined;
          const invoiceNumber = item.samplePreset
            ? undefined
            : form.invoiceNumber?.trim() || undefined;
          const invoiceDate = item.samplePreset
            ? undefined
            : item.override?.invoiceDate?.trim() || form.invoiceDate?.trim() || undefined;

          const { subtotal, taxAmount } = item.samplePreset
            ? resolveSubtotalAndTax(totalAmount)
            : items.length === 1
              ? resolveSubtotalAndTax(totalAmount, form.subtotal, form.taxAmount)
              : resolveSubtotalAndTax(totalAmount);

          const created = await docketPorts.claims.submit({
            vendorName,
            invoiceNumber,
            invoiceDate,
            category,
            currency,
            subtotal,
            taxAmount,
            totalAmount,
            department,
            description,
            lineItems:
              items.length === 1 && lineItems && lineItems.length > 0 ? lineItems : undefined,
            enqueueProcessing: false,
          });

          onStageChange?.({
            phase: "uploading",
            filename: item.file.name,
            index: idx + 1,
            total: items.length,
            percent: 10,
          });
          await docketPorts.claims.uploadDocument(created.id, item.file, "invoice", (pct) => {
            onFileProgress(item.localId, pct);
            onStageChange?.({
              phase: "uploading",
              filename: item.file.name,
              index: idx + 1,
              total: items.length,
              percent: pct,
            });
          });
          onFileProgress(item.localId, 100);
          onStageChange?.({
            phase: "uploaded",
            filename: item.file.name,
            index: idx + 1,
            total: items.length,
            percent: 100,
          });
          createdClaims.push(created);
        }
      }

      onStageChange?.({ phase: "starting_audit", total: items.length });
      return {
        claimIds: createdClaims.map((claim) => claim.id),
        claims: createdClaims,
      };
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["claims"] }),
        queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] }),
        queryClient.invalidateQueries({ queryKey: ["notifications"] }),
        queryClient.invalidateQueries({ queryKey: ["insights"] }),
      ]);
    },
  });
}

export interface StreamProgressState {
  stage: ProcessingStatusEvent["stage"];
  agents: {
    validation: AgentStepStatus;
    duplicate: AgentStepStatus;
    policy_rag: AgentStepStatus;
  };
  retryCount: number;
  maxRetries: number;
  message: string;
  error: string | null;
  usingPollingFallback: boolean;
}

const INITIAL_STREAM_STATE: StreamProgressState = {
  stage: "reading",
  agents: {
    validation: "pending",
    duplicate: "pending",
    policy_rag: "pending",
  },
  retryCount: 0,
  maxRetries: 3,
  message: "Reading receipt and normalizing invoice fields.",
  error: null,
  usingPollingFallback: false,
};

interface UseClaimProcessingMonitorOptions {
  claimId: string | null;
  enabled: boolean;
  onQualityGate: (claimId: string) => void;
  onComplete: (claimId: string) => void;
}

export function useClaimProcessingMonitor({
  claimId,
  enabled,
  onQualityGate,
  onComplete,
}: UseClaimProcessingMonitorOptions) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<StreamProgressState>(INITIAL_STREAM_STATE);
  const [attemptKey, setAttemptKey] = useState(0);
  const processedInFallbackRef = useRef<string | null>(null);
  const onQualityGateRef = useRef(onQualityGate);
  const onCompleteRef = useRef(onComplete);
  onQualityGateRef.current = onQualityGate;
  onCompleteRef.current = onComplete;

  useEffect(() => {
    if (!enabled || !claimId) {
      return;
    }

    setState(INITIAL_STREAM_STATE);
    processedInFallbackRef.current = null;
    let settled = false;

    if (!isFeatureMocked("claim_submit") && !isFeatureMocked("sse_stream")) {
      const triggerKey = `${claimId}-${attemptKey}`;
      if (processedInFallbackRef.current !== triggerKey) {
        processedInFallbackRef.current = triggerKey;
        void docketPorts.claims
          .get(claimId)
          .then((current) => {
            if (current.status === "submitted") {
              return docketPorts.claims.process(claimId);
            }
            return current;
          })
          .catch(() => {
            // SSE error / polling fallback surfaces failures cleanly.
          });
      }
    }

    const unsubscribe = docketPorts.claims.streamStatus(claimId, {
      onEvent: (event) => {
        setState((prev) => ({
          ...prev,
          stage: event.stage,
          agents: event.agents,
          retryCount: event.retryCount,
          maxRetries: event.maxRetries,
          message: event.message,
          error: event.error ?? null,
        }));

        if (event.stage === "quality_gate" && !settled) {
          settled = true;
          void queryClient.invalidateQueries({ queryKey: ["claims"] });
          void queryClient.invalidateQueries({ queryKey: ["insights"] });
          onQualityGateRef.current(claimId);
          return;
        }
        if (event.stage === "done" && !settled) {
          settled = true;
          void queryClient.invalidateQueries({ queryKey: ["claims"] });
          void queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
          void queryClient.invalidateQueries({ queryKey: ["insights"] });
          onCompleteRef.current(claimId);
        }
      },
      onError: (err) => {
        setState((prev) => {
          if (prev.usingPollingFallback) {
            return prev;
          }
          return {
            ...prev,
            stage: "error",
            error: err.message,
            message: "Processing interrupted.",
          };
        });
      },
      onFallbackPolling: () => {
        setState((prev) => ({
          ...prev,
          usingPollingFallback: true,
          stage: prev.stage === "error" ? "checking" : prev.stage,
          error: null,
        }));
      },
    });

    return () => {
      unsubscribe();
    };
  }, [attemptKey, claimId, enabled, queryClient]);

  const pollingQuery = useQuery({
    queryKey: ["claim-processing-poll", claimId, attemptKey],
    enabled: Boolean(claimId) && enabled && state.usingPollingFallback,
    queryFn: async () => {
      if (!claimId) {
        throw new Error("Claim ID missing.");
      }
      const current = await docketPorts.claims.get(claimId);
      if (
        current.status === "submitted" &&
        processedInFallbackRef.current !== `${claimId}-${attemptKey}`
      ) {
        processedInFallbackRef.current = `${claimId}-${attemptKey}`;
        return docketPorts.claims.process(claimId);
      }
      return current;
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "submitted" || status === "processing") {
        return 1000;
      }
      return false;
    },
  });

  useEffect(() => {
    if (!enabled || !claimId || !state.usingPollingFallback || !pollingQuery.data) {
      return;
    }
    const status = pollingQuery.data.status;
    if (status === "submitted") {
      setState((prev) => ({
        ...prev,
        stage: "reading",
        agents: { validation: "running", duplicate: "pending", policy_rag: "pending" },
        message: "Uploaded. Queuing field extraction and audit checks...",
        error: null,
        usingPollingFallback: true,
      }));
      return;
    }
    if (status === "processing") {
      setState((prev) => ({
        ...prev,
        stage: "checking",
        agents: { validation: "done", duplicate: "running", policy_rag: "running" },
        message: "Extracting fields and checking rules, duplicates, and policy evidence...",
        error: null,
        usingPollingFallback: true,
      }));
      return;
    }
    if (status === "needs_manual_correction") {
      onQualityGateRef.current(claimId);
      return;
    }
    setState({
      stage: "done",
      agents: { validation: "done", duplicate: "done", policy_rag: "done" },
      retryCount: 0,
      maxRetries: 3,
      message: "Audit complete.",
      error: null,
      usingPollingFallback: true,
    });
    onCompleteRef.current(claimId);
  }, [claimId, enabled, pollingQuery.data, state.usingPollingFallback]);

  useEffect(() => {
    if (!enabled || !state.usingPollingFallback || !pollingQuery.isError) {
      return;
    }
    const message =
      pollingQuery.error instanceof Error
        ? pollingQuery.error.message
        : "Unable to check claim processing status.";
    setState((prev) => ({
      ...prev,
      stage: "error",
      error: message,
      message: "Processing failed.",
    }));
  }, [enabled, pollingQuery.error, pollingQuery.isError, state.usingPollingFallback]);

  const retry = () => {
    setAttemptKey((value) => value + 1);
  };

  return {
    stream: state,
    retry,
    isStreamMocked: isFeatureMocked("sse_stream"),
  };
}

export function useBatchClaimsQuery(claimIds: string[], enabled: boolean) {
  return useQuery({
    queryKey: ["submit-batch-results", claimIds],
    enabled: enabled && claimIds.length > 0,
    queryFn: async () => Promise.all(claimIds.map((id) => docketPorts.claims.get(id))),
  });
}
