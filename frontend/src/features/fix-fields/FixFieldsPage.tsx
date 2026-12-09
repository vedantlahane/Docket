import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import {
  buildOrderedFixFields,
  type FixFieldKey,
  useDocumentPreviewUrlQuery,
  useFixFieldsClaimQuery,
  useResumeClaimMutation,
} from "@/features/fix-fields/useFixFields";
import { formatConfidence, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  Empty,
  ErrorState,
  Input,
  PageTitle,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

export interface FixFieldsPageProps {
  claimId: string;
  batchIdsParam?: string;
}

type FixFieldValues = Record<FixFieldKey, string>;

const EMPTY_VALUES: FixFieldValues = {
  vendor_name: "",
  invoice_number: "",
  invoice_date: "",
  subtotal: "",
  tax_amount: "",
  total_amount: "",
  category: "",
};

function valuesFromOrderedFields(fields: ReturnType<typeof buildOrderedFixFields>): FixFieldValues {
  const next: FixFieldValues = { ...EMPTY_VALUES };
  for (const field of fields) {
    next[field.key] = field.initialValue;
  }
  return next;
}

export function FixFieldsPage({ claimId, batchIdsParam }: FixFieldsPageProps) {
  const navigate = useNavigate();
  const claimQuery = useFixFieldsClaimQuery(claimId);
  const showSkeleton = useDelayedLoading(claimQuery.isLoading);
  const primaryDoc = claimQuery.data?.documents[0];
  const docPreviewQuery = useDocumentPreviewUrlQuery(primaryDoc?.id);
  const resumeMutation = useResumeClaimMutation(claimId);

  const orderedFields = claimQuery.data ? buildOrderedFixFields(claimQuery.data) : [];
  const [values, setValues] = useState<FixFieldValues>(EMPTY_VALUES);
  const [initializedForId, setInitializedForId] = useState<string | null>(null);
  const [focusedFieldKey, setFocusedFieldKey] = useState<FixFieldKey | null>(null);
  const [hoveredFieldKey, setHoveredFieldKey] = useState<FixFieldKey | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!claimQuery.data || initializedForId === claimQuery.data.id) {
      return;
    }
    const ordered = buildOrderedFixFields(claimQuery.data);
    setValues(valuesFromOrderedFields(ordered));
    setFocusedFieldKey(null);
    setHoveredFieldKey(ordered[0]?.key ?? null);
    setInitializedForId(claimQuery.data.id);
  }, [claimQuery.data, initializedForId]);

  const activeFieldKey = focusedFieldKey ?? hoveredFieldKey ?? orderedFields[0]?.key ?? null;
  const activeField = orderedFields.find((item) => item.key === activeFieldKey) ?? null;

  const handleFieldChange = (key: FixFieldKey, value: string) => {
    setFormError(null);
    setValues((prev) => ({ ...prev, [key]: value }));
  };

  const handleSaveAndRecheck = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormError(null);

    const vendorName = values.vendor_name.trim();
    const invoiceNumber = values.invoice_number.trim();
    const invoiceDate = values.invoice_date.trim();
    const category = values.category.trim();
    const subtotal = Number(values.subtotal);
    const taxAmount = Number(values.tax_amount);
    const totalAmount = Number(values.total_amount);

    if (!vendorName) {
      setFormError("Vendor cannot be empty.");
      return;
    }
    if (!invoiceDate) {
      setFormError("Invoice date is required.");
      return;
    }
    if (!Number.isFinite(totalAmount) || totalAmount <= 0) {
      setFormError("Total amount must be greater than zero.");
      return;
    }
    if (!Number.isFinite(subtotal) || subtotal < 0) {
      setFormError("Subtotal must be zero or more.");
      return;
    }
    if (!Number.isFinite(taxAmount) || taxAmount < 0) {
      setFormError("Tax must be zero or more.");
      return;
    }

    try {
      await resumeMutation.mutateAsync({
        vendorName,
        invoiceNumber: invoiceNumber || undefined,
        invoiceDate,
        subtotal,
        taxAmount,
        totalAmount,
        category: category || undefined,
        requeueProcessing: true,
      });

      void navigate({
        to: "/submit",
        search: {
          resumeClaimId: claimId,
          batchIds: batchIdsParam,
        },
      });
    } catch {
      // Inline ErrorState displays resumeMutation.error
    }
  };

  const isRealPdf =
    !isFeatureMocked("document_retrieval") && primaryDoc?.contentType === "application/pdf";

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>

      <PageTitle
        title="What did we misread?"
        subtitle={claimQuery.data?.claimNumber}
        isMock={isFeatureMocked("manual_correction_resume")}
      />

      {showSkeleton ? (
        <div className="grid gap-8 md:grid-cols-12">
          <Skeleton className="aspect-4/5 w-full md:col-span-5" />
          <div className="space-y-4 md:col-span-7">
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
          </div>
        </div>
      ) : null}

      {claimQuery.isError ? (
        <ErrorState
          message="Could not load claim fields."
          cause={claimQuery.error instanceof Error ? claimQuery.error.message : undefined}
          requestId={
            claimQuery.error instanceof DocketApiError ? claimQuery.error.requestId : undefined
          }
          onRetry={() => void claimQuery.refetch()}
        />
      ) : null}

      {claimQuery.data ? (
        <div className="grid items-start gap-8 md:grid-cols-12">
          <figure className="space-y-2 md:col-span-5">
            {primaryDoc ? (
              <>
                <div className="relative aspect-4/5 w-full overflow-hidden border border-line bg-paper-2">
                  {docPreviewQuery.data ? (
                    isRealPdf ? (
                      <iframe
                        title={sanitizeFilename(primaryDoc.filename)}
                        src={docPreviewQuery.data}
                        className="h-full w-full border-0"
                      />
                    ) : (
                      <img
                        src={docPreviewQuery.data}
                        alt={`Invoice preview for ${claimQuery.data.claimNumber}`}
                        className="h-full w-full object-contain"
                      />
                    )
                  ) : docPreviewQuery.isError ? (
                    <div className="flex h-full items-center justify-center p-4 text-center text-body text-ink-2">
                      Preview unavailable.
                    </div>
                  ) : (
                    <Skeleton className="h-full w-full" />
                  )}

                  {activeField?.bbox && !isRealPdf ? (
                    <svg
                      viewBox="0 0 100 100"
                      preserveAspectRatio="none"
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-0 h-full w-full"
                    >
                      <rect
                        data-testid={`bbox-${activeField.key}`}
                        x={activeField.bbox.x * 100}
                        y={activeField.bbox.y * 100}
                        width={activeField.bbox.width * 100}
                        height={activeField.bbox.height * 100}
                        fill="var(--color-highlighter)"
                        stroke="var(--color-ink)"
                        strokeWidth="0.7"
                      />
                    </svg>
                  ) : null}
                </div>
                <figcaption className="space-y-1">
                  <p className="truncate font-mono text-meta text-ink-2">
                    {sanitizeFilename(primaryDoc.filename)}
                  </p>
                  {activeField?.bbox ? (
                    <p className="font-mono text-meta text-ink-2">
                      Highlighting {activeField.label}
                    </p>
                  ) : null}
                </figcaption>
              </>
            ) : (
              <Empty message="No document uploaded." detail="Enter the invoice values directly." />
            )}
          </figure>

          <form onSubmit={handleSaveAndRecheck} noValidate className="space-y-6 md:col-span-7">
            <ul aria-label="Extracted invoice fields" className="border-t border-line">
              {orderedFields.map((field) => {
                const inputId = `fix-field-${field.key}`;
                const confidenceText = field.isMissing
                  ? "missing"
                  : formatConfidence(field.confidence);

                return (
                  <li
                    key={field.key}
                    onMouseEnter={() => setHoveredFieldKey(field.key)}
                    className="space-y-2 border-b border-line py-4"
                  >
                    <div className="flex items-center justify-between gap-4">
                      <label htmlFor={inputId} className="text-body text-ink">
                        {field.label}
                      </label>
                      {field.needsReview ? (
                        <Dot
                          tone="medium"
                          label={confidenceText}
                          className="font-mono text-meta text-ink-2"
                        />
                      ) : (
                        <span className="font-mono text-meta text-ink-2 tabular-nums">
                          {confidenceText}
                        </span>
                      )}
                    </div>
                    <Input
                      id={inputId}
                      type="text"
                      inputMode={field.isNumeric ? "decimal" : undefined}
                      value={values[field.key]}
                      placeholder={field.key === "invoice_date" ? "YYYY-MM-DD" : ""}
                      onFocus={() => setFocusedFieldKey(field.key)}
                      onBlur={() =>
                        setFocusedFieldKey((prev) => (prev === field.key ? null : prev))
                      }
                      onChange={(event) => handleFieldChange(field.key, event.target.value)}
                      className={field.isNumeric ? "font-mono tabular-nums" : undefined}
                    />
                  </li>
                );
              })}
            </ul>

            {formError ? (
              <p role="alert" className="text-body text-ink">
                {formError}
              </p>
            ) : null}

            {resumeMutation.isError ? (
              <ErrorState
                message="Could not save corrections and resume processing."
                cause={
                  resumeMutation.error instanceof Error ? resumeMutation.error.message : undefined
                }
                requestId={
                  resumeMutation.error instanceof DocketApiError
                    ? resumeMutation.error.requestId
                    : undefined
                }
              />
            ) : null}

            <div className="pt-2">
              <Button type="submit" disabled={resumeMutation.isPending}>
                {resumeMutation.isPending ? "Saving..." : "Save and re-check"}
              </Button>
            </div>
          </form>
        </div>
      ) : null}
    </section>
  );
}
