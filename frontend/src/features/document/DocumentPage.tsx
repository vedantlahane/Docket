import { Link } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { TransformComponent, TransformWrapper } from "react-zoom-pan-pinch";
import { toast } from "sonner";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import type { BoundingBox, ClaimDetail, ExtractedField, Finding } from "@/api/schemas";
import { ClaimSubnav } from "@/features/claim/ClaimSubnav";
import {
  useClaimDetailQuery,
  useClaimFindingsQuery,
  useDeleteClaimDocumentMutation,
} from "@/features/claim/useClaim";
import {
  buildOrderedFixFields,
  useDocumentPreviewUrlQuery,
} from "@/features/fix-fields/useFixFields";
import { useAuthStore } from "@/lib/auth";
import { formatConfidence, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  Empty,
  ErrorState,
  Hairline,
  PageTitle,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

const LazyPdfPageViewer = lazy(() => import("@/features/document/PdfPageViewer"));

export interface DocumentPageProps {
  claimId: string;
}

interface DisplayField {
  key: string;
  label: string;
  value: string | null;
  confidence: number;
  bbox: BoundingBox | null;
}

function buildDisplayFields(claim: ClaimDetail): DisplayField[] {
  if (claim.extractedFields.length > 0) {
    return claim.extractedFields.map((field: ExtractedField) => ({
      key: field.key,
      label: field.label,
      value: field.value,
      confidence: field.confidence,
      bbox: field.bbox,
    }));
  }

  return buildOrderedFixFields(claim).map((field) => ({
    key: field.key,
    label: field.label,
    value: field.initialValue || null,
    confidence: field.confidence,
    bbox: field.bbox,
  }));
}

export function DocumentPage({ claimId }: DocumentPageProps) {
  const user = useAuthStore((state) => state.user);
  const claimQuery = useClaimDetailQuery(claimId);
  const findingsQuery = useClaimFindingsQuery(claimId);
  const deleteDocumentMutation = useDeleteClaimDocumentMutation(claimId);
  const documents = claimQuery.data?.documents ?? [];
  const [selectedDocIndex, setSelectedDocIndex] = useState(0);
  const [manualPage, setManualPage] = useState<number | null>(null);
  const [numPages, setNumPages] = useState(1);

  useEffect(() => {
    setSelectedDocIndex(0);
    setManualPage(null);
    setNumPages(1);
  }, [claimId]);

  const primaryDoc = documents[selectedDocIndex] ?? documents[0];
  const docUrlQuery = useDocumentPreviewUrlQuery(primaryDoc?.id);

  const [focusedFieldKey, setFocusedFieldKey] = useState<string | null>(null);
  const [hoveredFieldKey, setHoveredFieldKey] = useState<string | null>(null);
  const [hoveredFindingKey, setHoveredFindingKey] = useState<string | null>(null);

  const isLoading = claimQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  const claim = claimQuery.data;
  const findings = (findingsQuery.data ?? []).filter(
    (finding): finding is Finding & { sourceFieldKey: string } => Boolean(finding.sourceFieldKey),
  );
  const fields = claim ? buildDisplayFields(claim) : [];

  const activeFieldKey = focusedFieldKey ?? hoveredFindingKey ?? hoveredFieldKey ?? null;
  const activeField = fields.find((f) => f.key === activeFieldKey) ?? null;

  const isPdfDocument =
    !isFeatureMocked("document_retrieval") && primaryDoc?.contentType === "application/pdf";

  const activePage = Math.max(1, Math.min(manualPage ?? activeField?.bbox?.page ?? 1, numPages));
  const showBboxOverlay =
    Boolean(activeField?.bbox) && (!isPdfDocument || (activeField?.bbox?.page ?? 1) === activePage);

  const bboxOverlay =
    activeField?.bbox && showBboxOverlay ? (
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full mix-blend-multiply dark:mix-blend-normal"
      >
        <rect
          data-testid={`doc-bbox-${activeField.key}`}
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

  const downloadHref = primaryDoc?.previewUrl ?? docUrlQuery.data;
  const safeFilename = sanitizeFilename(primaryDoc?.filename);
  const canDeletePrimaryDoc = Boolean(
    primaryDoc &&
      claim &&
      user &&
      (user.id === claim.submitterId || user.role === "admin") &&
      (claim.status === "submitted" ||
        claim.status === "needs_manual_correction" ||
        claim.status === "clarification_requested"),
  );

  const handleDeletePrimaryDoc = () => {
    if (!primaryDoc) return;
    deleteDocumentMutation.mutate(primaryDoc.id, {
      onSuccess: () => {
        setSelectedDocIndex(0);
        toast.success(`Removed ${safeFilename}.`);
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : "Could not remove document.");
      },
    });
  };

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>

      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <PageTitle
          title="Document"
          subtitle={
            claim ? `${claim.vendorName ?? "Unknown vendor"} · ${claim.claimNumber}` : undefined
          }
          isMock={isFeatureMocked("document_retrieval")}
        />
        <div className="flex flex-wrap items-center gap-4">
          {primaryDoc && downloadHref ? (
            <a
              href={downloadHref}
              download={safeFilename}
              className="inline-flex min-h-11 items-center text-body text-ink-2 underline underline-offset-4 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
            >
              Download original
            </a>
          ) : null}
          {canDeletePrimaryDoc ? (
            <Button
              type="button"
              variant="text"
              size="compact"
              className="text-risk-high"
              disabled={deleteDocumentMutation.isPending}
              onClick={handleDeletePrimaryDoc}
            >
              {deleteDocumentMutation.isPending ? "Removing..." : "Remove document"}
            </Button>
          ) : null}
        </div>
      </div>

      <ClaimSubnav
        claimId={claimId}
        active="document"
        showFixFields={claim?.status === "needs_manual_correction"}
      />

      {claimQuery.isError ? (
        <ErrorState
          message="Could not load claim document."
          cause={claimQuery.error instanceof Error ? claimQuery.error.message : undefined}
          requestId={
            claimQuery.error instanceof DocketApiError ? claimQuery.error.requestId : undefined
          }
          onRetry={() => void claimQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="grid gap-8 md:grid-cols-12">
          <Skeleton className="aspect-4/5 w-full md:col-span-7" />
          <div className="space-y-4 md:col-span-5">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        </div>
      ) : null}

      {claim && !isLoading ? (
        <div className="grid items-start gap-8 md:grid-cols-12">
          <div className="space-y-3 md:col-span-7">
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
              <TransformWrapper minScale={0.75} maxScale={4} initialScale={1}>
                {({ zoomIn, zoomOut, resetTransform }) => (
                  <div className="space-y-3">
                    <div
                      className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2"
                      role="toolbar"
                      aria-label="Document zoom controls"
                    >
                      <span className="truncate font-mono text-meta text-ink-2">
                        {safeFilename}
                      </span>
                      <div className="flex flex-wrap items-center gap-2">
                        {isPdfDocument && numPages > 1 ? (
                          <div className="flex items-center gap-1 border-r border-line pr-2">
                            <Button
                              type="button"
                              variant="text"
                              disabled={activePage <= 1}
                              onClick={() => setManualPage(Math.max(1, activePage - 1))}
                              aria-label="Previous page"
                            >
                              Prev
                            </Button>
                            <span className="font-mono text-meta tabular-nums text-ink-2">
                              {activePage}/{numPages}
                            </span>
                            <Button
                              type="button"
                              variant="text"
                              disabled={activePage >= numPages}
                              onClick={() => setManualPage(Math.min(numPages, activePage + 1))}
                              aria-label="Next page"
                            >
                              Next
                            </Button>
                          </div>
                        ) : null}
                        <Button
                          type="button"
                          variant="text"
                          onClick={() => zoomIn()}
                          aria-label="Zoom in"
                        >
                          +
                        </Button>
                        <Button
                          type="button"
                          variant="text"
                          onClick={() => zoomOut()}
                          aria-label="Zoom out"
                        >
                          -
                        </Button>
                        <Button type="button" variant="text" onClick={() => resetTransform()}>
                          Reset
                        </Button>
                      </div>
                    </div>

                    <div className="overflow-hidden border border-line bg-paper-2">
                      <TransformComponent wrapperClass="w-full" contentClass="w-full">
                        {docUrlQuery.data ? (
                          isPdfDocument ? (
                            <Suspense
                              fallback={
                                <div className="flex aspect-4/5 w-full items-center justify-center text-body text-ink-2">
                                  Loading document...
                                </div>
                              }
                            >
                              <LazyPdfPageViewer
                                url={docUrlQuery.data}
                                pageNumber={activePage}
                                onPageCountChange={setNumPages}
                                overlay={bboxOverlay}
                              />
                            </Suspense>
                          ) : (
                            <div className="relative w-full">
                              <img
                                src={docUrlQuery.data}
                                alt={`Source document for ${claim.claimNumber}`}
                                className="block h-auto w-full"
                              />
                              {bboxOverlay}
                            </div>
                          )
                        ) : docUrlQuery.isError ? (
                          <div className="flex aspect-4/5 w-full items-center justify-center p-6 text-body text-ink-2">
                            Document preview could not be loaded.
                          </div>
                        ) : (
                          <Skeleton className="aspect-4/5 w-full" />
                        )}
                      </TransformComponent>
                    </div>

                    {activeField?.bbox ? (
                      <p className="font-mono text-meta text-ink-2">
                        Highlighting {activeField.label}
                      </p>
                    ) : null}
                  </div>
                )}
              </TransformWrapper>
            ) : (
              <Empty
                message="No source document attached."
                detail="This claim was submitted without a file."
              />
            )}
          </div>

          <div className="space-y-8 md:col-span-5">
            <section aria-labelledby="doc-fields-heading" className="space-y-3">
              <h2
                id="doc-fields-heading"
                className="font-mono text-meta uppercase tracking-wider text-ink-2"
              >
                Extracted fields
              </h2>
              <ul aria-label="Extracted fields" className="border-t border-line">
                {fields.map((field) => {
                  const isLowConfidence = field.confidence < 0.8 || !field.value;
                  const isHighlighted = activeFieldKey === field.key;
                  return (
                    <li
                      key={field.key}
                      data-highlighted={isHighlighted ? "true" : "false"}
                      onMouseEnter={() => setHoveredFieldKey(field.key)}
                      onMouseLeave={() =>
                        setHoveredFieldKey((prev) => (prev === field.key ? null : prev))
                      }
                      className={`space-y-1 border-b border-line py-3 transition-colors duration-150 ${
                        isHighlighted ? "bg-highlighter" : ""
                      }`}
                    >
                      <button
                        type="button"
                        onFocus={() => setFocusedFieldKey(field.key)}
                        onBlur={() =>
                          setFocusedFieldKey((prev) => (prev === field.key ? null : prev))
                        }
                        onClick={() => {
                          setManualPage(null);
                          setFocusedFieldKey(field.key);
                        }}
                        className="flex min-h-11 w-full cursor-pointer items-baseline justify-between gap-2 text-left focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                      >
                        <span className="text-body text-ink-2">
                          {field.label}
                          {field.bbox && field.bbox.page > 1 ? (
                            <span className="ml-2 font-mono text-meta text-ink-3">
                              p.{field.bbox.page}
                            </span>
                          ) : null}
                        </span>
                        <span className="inline-flex items-center gap-2 font-mono text-meta text-ink tabular-nums">
                          <span className="inline-block h-1 w-10 bg-line" aria-hidden="true">
                            <span
                              className="block h-full bg-ink"
                              style={{
                                width: `${Math.max(4, Math.min(100, Math.round(field.confidence * 100)))}%`,
                              }}
                            />
                          </span>
                          <span>
                            {formatConfidence(field.confidence)}
                            {isLowConfidence ? " ?" : ""}
                          </span>
                        </span>
                      </button>

                      <div className="flex items-baseline justify-between gap-2">
                        <span className="text-body text-ink">
                          {field.value ?? "—"}
                          {isLowConfidence ? " ?" : ""}
                        </span>
                        {isLowConfidence ? (
                          <TextLink asChild arrow="right">
                            <Link to="/claims/$claimId/fix-fields" params={{ claimId }}>
                              Correct
                            </Link>
                          </TextLink>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>

            {findings.length > 0 ? (
              <>
                <Hairline />
                <section aria-labelledby="doc-findings-heading" className="space-y-3">
                  <h2
                    id="doc-findings-heading"
                    className="font-mono text-meta uppercase tracking-wider text-ink-2"
                  >
                    Linked findings
                  </h2>
                  <ul aria-label="Findings linked to fields" className="border-t border-line">
                    {findings.map((finding) => (
                      <li
                        key={finding.id}
                        onMouseEnter={() => setHoveredFindingKey(finding.sourceFieldKey)}
                        onMouseLeave={() =>
                          setHoveredFindingKey((prev) =>
                            prev === finding.sourceFieldKey ? null : prev,
                          )
                        }
                        className="border-b border-line py-3"
                      >
                        <button
                          type="button"
                          onFocus={() => setHoveredFindingKey(finding.sourceFieldKey)}
                          onBlur={() =>
                            setHoveredFindingKey((prev) =>
                              prev === finding.sourceFieldKey ? null : prev,
                            )
                          }
                          onClick={() => {
                            setManualPage(null);
                            setFocusedFieldKey(finding.sourceFieldKey);
                          }}
                          className="flex min-h-11 w-full cursor-pointer flex-col items-start gap-1 text-left focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                        >
                          <Dot
                            tone={
                              finding.severity === "violation" || finding.severity === "critical"
                                ? "high"
                                : finding.severity === "warning"
                                  ? "medium"
                                  : "low"
                            }
                            label={finding.title}
                          />
                          <span className="font-mono text-meta text-ink-2">
                            Source: {finding.sourceFieldKey}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              </>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
