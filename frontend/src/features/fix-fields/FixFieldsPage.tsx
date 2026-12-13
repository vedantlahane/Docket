import { Link, useNavigate } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import { ClaimSubnav } from "@/features/claim/ClaimSubnav";
import {
  buildOrderedFixFields,
  type FixFieldKey,
  useDocumentPreviewUrlQuery,
  useFixFieldsClaimQuery,
  useResumeClaimMutation,
} from "@/features/fix-fields/useFixFields";
import { CURRENCIES, EXPENSE_CATEGORIES } from "@/features/submit/useSubmit";
import { formatAmount, formatConfidence, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  Empty,
  ErrorState,
  Field,
  Input,
  PageTitle,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

const LazyPdfPageViewer = lazy(() => import("@/features/document/PdfPageViewer"));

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
  const documents = claimQuery.data?.documents ?? [];
  const [selectedDocIndex, setSelectedDocIndex] = useState(0);
  const [manualPage, setManualPage] = useState<number | null>(null);
  const [numPages, setNumPages] = useState(1);

  const showSkeleton = useDelayedLoading(claimQuery.isLoading);
  const primaryDoc = documents[selectedDocIndex] ?? documents[0];
  const docPreviewQuery = useDocumentPreviewUrlQuery(primaryDoc?.id);
  const resumeMutation = useResumeClaimMutation(claimId);

  const orderedFields = claimQuery.data ? buildOrderedFixFields(claimQuery.data) : [];
  const [values, setValues] = useState<FixFieldValues>(EMPTY_VALUES);
  const [currency, setCurrency] = useState("INR");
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
    setCurrency(claimQuery.data.currency);
    setSelectedDocIndex(0);
    setManualPage(null);
    setNumPages(1);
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
        currency,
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

  const activePage = Math.max(1, Math.min(manualPage ?? activeField?.bbox?.page ?? 1, numPages));
  const showBboxOverlay =
    Boolean(activeField?.bbox) && (!isRealPdf || (activeField?.bbox?.page ?? 1) === activePage);

  const bboxOverlay =
    activeField?.bbox && showBboxOverlay ? (
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full mix-blend-multiply dark:mix-blend-normal"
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
    ) : null;

  const parsedSubtotal = Number(values.subtotal);
  const parsedTax = Number(values.tax_amount);
  const parsedTotal = Number(values.total_amount);
  const arithmeticSum =
    (Number.isFinite(parsedSubtotal) ? parsedSubtotal : 0) +
    (Number.isFinite(parsedTax) ? parsedTax : 0);
  const arithmeticMismatch =
    Number.isFinite(parsedSubtotal) &&
    Number.isFinite(parsedTax) &&
    Number.isFinite(parsedTotal) &&
    parsedTotal > 0 &&
    Math.abs(arithmeticSum - parsedTotal) > 0.01;

  const categoryOptions = EXPENSE_CATEGORIES.some((c) => c.value === values.category)
    ? EXPENSE_CATEGORIES
    : values.category
      ? [{ value: values.category, label: values.category }, ...EXPENSE_CATEGORIES]
      : EXPENSE_CATEGORIES;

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

      <ClaimSubnav claimId={claimId} active="fix-fields" showFixFields />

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
            {documents.length > 1 ? (
              <div
                role="tablist"
                aria-label="Claim documents"
                className="flex flex-wrap gap-2 border-b border-line pb-2"
              >
                {documents.map((doc, idx) => {
                  const selected = idx === selectedDocIndex;
                  return (
                    <button
                      key={doc.id}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      onClick={() => {
                        setSelectedDocIndex(idx);
                        setManualPage(null);
                        setNumPages(1);
                      }}
                      className={`min-h-11 border px-3 font-mono text-meta transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                        selected
                          ? "border-ink bg-ink text-paper"
                          : "border-line bg-paper text-ink-2 hover:text-ink"
                      }`}
                    >
                      {idx + 1}. {sanitizeFilename(doc.filename)}
                    </button>
                  );
                })}
              </div>
            ) : null}

            {primaryDoc ? (
              <>
                {isRealPdf && numPages > 1 ? (
                  <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
                    <span className="font-mono text-meta tabular-nums text-ink-2">
                      Page {activePage} of {numPages}
                    </span>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="text"
                        size="compact"
                        disabled={activePage <= 1}
                        onClick={() => setManualPage(Math.max(1, activePage - 1))}
                      >
                        Prev
                      </Button>
                      <Button
                        type="button"
                        variant="text"
                        size="compact"
                        disabled={activePage >= numPages}
                        onClick={() => setManualPage(Math.min(numPages, activePage + 1))}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                ) : null}

                <div className="overflow-hidden border border-line bg-paper-2">
                  {docPreviewQuery.data ? (
                    isRealPdf ? (
                      <Suspense
                        fallback={
                          <div className="flex aspect-4/5 w-full items-center justify-center text-body text-ink-2">
                            Loading PDF...
                          </div>
                        }
                      >
                        <LazyPdfPageViewer
                          url={docPreviewQuery.data}
                          pageNumber={activePage}
                          onPageCountChange={setNumPages}
                          overlay={bboxOverlay}
                        />
                      </Suspense>
                    ) : (
                      <div className="relative w-full">
                        <img
                          src={docPreviewQuery.data}
                          alt={`Invoice preview for ${claimQuery.data.claimNumber}`}
                          className="block h-auto w-full"
                        />
                        {bboxOverlay}
                      </div>
                    )
                  ) : docPreviewQuery.isError ? (
                    <div className="flex aspect-4/5 w-full items-center justify-center p-4 text-center text-body text-ink-2">
                      Preview unavailable.
                    </div>
                  ) : (
                    <Skeleton className="aspect-4/5 w-full" />
                  )}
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
                    onMouseEnter={() => {
                      setManualPage(null);
                      setHoveredFieldKey(field.key);
                    }}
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
                    {field.key === "category" ? (
                      <Select
                        value={values.category}
                        onValueChange={(value) => handleFieldChange("category", value)}
                      >
                        <SelectTrigger
                          id={inputId}
                          onFocus={() => {
                            setManualPage(null);
                            setFocusedFieldKey(field.key);
                          }}
                          onBlur={() =>
                            setFocusedFieldKey((prev) => (prev === field.key ? null : prev))
                          }
                        >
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
                    ) : (
                      <Input
                        id={inputId}
                        type="text"
                        inputMode={field.isNumeric ? "decimal" : undefined}
                        value={values[field.key]}
                        placeholder={field.key === "invoice_date" ? "YYYY-MM-DD" : ""}
                        onFocus={() => {
                          setManualPage(null);
                          setFocusedFieldKey(field.key);
                        }}
                        onBlur={() =>
                          setFocusedFieldKey((prev) => (prev === field.key ? null : prev))
                        }
                        onChange={(event) => handleFieldChange(field.key, event.target.value)}
                        className={field.isNumeric ? "font-mono tabular-nums" : undefined}
                      />
                    )}
                  </li>
                );
              })}
            </ul>

            <Field id="fix-field-currency" label="Currency">
              <Select value={currency} onValueChange={setCurrency}>
                <SelectTrigger id="fix-field-currency">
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
            </Field>

            {arithmeticMismatch ? (
              <p
                role="status"
                className="border-l-2 border-ink bg-highlighter px-3 py-2 font-mono text-meta text-ink"
              >
                Subtotal + tax ({formatAmount(arithmeticSum, currency)}) differs from total (
                {formatAmount(parsedTotal, currency)}).
              </p>
            ) : null}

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

            {resumeMutation.isPending ? (
              <div
                role="status"
                aria-live="polite"
                className="border border-line bg-paper-2 px-3 py-2"
              >
                <Dot
                  tone="medium"
                  state="pulse"
                  label="Saving corrected fields & queuing audit re-check..."
                  className="font-mono text-meta"
                />
              </div>
            ) : null}

            <div className="pt-2">
              <Button type="submit" disabled={resumeMutation.isPending}>
                {resumeMutation.isPending ? "Saving & re-checking..." : "Save and re-check"}
              </Button>
            </div>
          </form>
        </div>
      ) : null}
    </section>
  );
}
