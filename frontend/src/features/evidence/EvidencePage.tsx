import { Link } from "@tanstack/react-router";
import { diffWords } from "diff";
import { useEffect } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import type {
  ClaimDetail,
  DuplicateMatch,
  Finding,
  PolicyCitation,
} from "@/api/schemas";
import { useClaimDetailQuery, useClaimFindingsQuery } from "@/features/claim/useClaim";
import {
  formatAmount,
  formatConfidence,
  formatShortDate,
} from "@/lib/format";
import {
  Dot,
  type DotTone,
  Empty,
  ErrorState,
  Hairline,
  PageTitle,
  SafeMarkdown,
  Skeleton,
  TextLink,
  useDelayedLoading,
} from "@/ui";

export interface EvidencePageProps {
  claimId: string;
  anchor?: string;
}

function severityDot(severity: Finding["severity"]): { tone: DotTone; label: string } {
  switch (severity) {
    case "critical":
    case "violation":
      return { tone: "high", label: severity === "critical" ? "Critical" : "Violation" };
    case "warning":
      return { tone: "medium", label: "Warning" };
    default:
      return { tone: "low", label: "Pass" };
  }
}

function HighlightedExcerpt({ excerpt, citedSpan }: { excerpt: string; citedSpan?: string }) {
  const trimmedSpan = citedSpan?.trim();
  if (trimmedSpan) {
    const idx = excerpt.toLowerCase().indexOf(trimmedSpan.toLowerCase());
    if (idx !== -1) {
      const before = excerpt.slice(0, idx);
      const match = excerpt.slice(idx, idx + trimmedSpan.length);
      const after = excerpt.slice(idx + trimmedSpan.length);
      return (
        <p className="text-body text-ink">
          {before}
          <mark className="bg-highlighter px-0.5 text-ink">{match}</mark>
          {after}
        </p>
      );
    }
  }

  const fallbackMatch = /(?:INR|USD|EUR|GBP)\s?[\d,]+(?:\s+per\s+night)?/i.exec(excerpt);
  if (fallbackMatch) {
    const idx = fallbackMatch.index;
    const matched = fallbackMatch[0];
    return (
      <p className="text-body text-ink">
        {excerpt.slice(0, idx)}
        <mark className="bg-highlighter px-0.5 text-ink">{matched}</mark>
        {excerpt.slice(idx + matched.length)}
      </p>
    );
  }

  return <p className="text-body text-ink">{excerpt}</p>;
}

function DiffCell({
  currentText,
  matchedText,
  side,
}: {
  currentText: string;
  matchedText: string;
  side: "current" | "matched";
}) {
  if (currentText === matchedText) {
    return <span>{side === "current" ? currentText : matchedText}</span>;
  }

  const tokens = diffWords(currentText, matchedText);
  return (
    <span>
      {tokens.map((part, idx) => {
        if (side === "current" && part.added) {
          return null;
        }
        if (side === "matched" && part.removed) {
          return null;
        }
        const isChanged = side === "current" ? Boolean(part.removed) : Boolean(part.added);
        const key = `${side}-${idx}-${part.value.slice(0, 12)}`;
        return isChanged ? (
          <mark key={key} className="bg-highlighter px-0.5 text-ink">
            {part.value}
          </mark>
        ) : (
          <span key={key}>{part.value}</span>
        );
      })}
    </span>
  );
}

interface DiffFieldRow {
  key: string;
  label: string;
  currentText: string;
  matchedText: string;
}

function buildDuplicateRows(claim: ClaimDetail, match: DuplicateMatch): DiffFieldRow[] {
  if (match.differences.length > 0) {
    return match.differences.map((item) => ({
      key: item.field,
      label: item.label,
      currentText: item.currentValue,
      matchedText: item.matchedValue,
    }));
  }

  return [
    {
      key: "vendorName",
      label: "Vendor",
      currentText: claim.vendorName ?? "—",
      matchedText: match.vendorName ?? "—",
    },
    {
      key: "invoiceNumber",
      label: "Invoice no.",
      currentText: claim.invoiceNumber ?? "—",
      matchedText: match.invoiceNumber ?? "—",
    },
    {
      key: "invoiceDate",
      label: "Date",
      currentText: claim.invoiceDate ?? "—",
      matchedText: match.invoiceDate ?? "—",
    },
    {
      key: "totalAmount",
      label: "Amount",
      currentText: String(claim.totalAmount),
      matchedText: String(match.totalAmount),
    },
  ];
}

function collectDocumentVersionCounts(citations: PolicyCitation[]): Map<string, Set<string>> {
  const versionsByDoc = new Map<string, Set<string>>();
  for (const citation of citations) {
    const key = citation.document.toLowerCase();
    const existing = versionsByDoc.get(key) ?? new Set<string>();
    existing.add(citation.version);
    versionsByDoc.set(key, existing);
  }
  return versionsByDoc;
}

export function EvidencePage({ claimId, anchor }: EvidencePageProps) {
  const claimQuery = useClaimDetailQuery(claimId);
  const findingsQuery = useClaimFindingsQuery(claimId);

  const isLoading = claimQuery.isLoading || findingsQuery.isLoading;
  const showSkeleton = useDelayedLoading(isLoading);

  useEffect(() => {
    if (!anchor || isLoading) {
      return;
    }
    const target = document.getElementById(anchor);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [anchor, isLoading]);

  const claim = claimQuery.data;
  const findings = findingsQuery.data ?? [];

  const validationFindings = findings.filter(
    (f): f is Extract<Finding, { agentType: "validation" }> => f.agentType === "validation",
  );
  const duplicateFindings = findings.filter(
    (f): f is Extract<Finding, { agentType: "duplicate" }> => f.agentType === "duplicate",
  );
  const policyFindings = findings.filter(
    (f): f is Extract<Finding, { agentType: "policy_rag" }> => f.agentType === "policy_rag",
  );

  const duplicateMatches = duplicateFindings.flatMap((f) => f.matches);
  const allCitations = findings.flatMap((f) => f.citations);
  const docVersionCounts = collectDocumentVersionCounts(allCitations);

  const primaryValidation = validationFindings[0];
  const validationChecks = primaryValidation?.checks;
  const computedTotal =
    validationChecks?.recalculatedTotal ??
    (claim ? Math.round((claim.subtotal + claim.taxAmount) * 100) / 100 : null);
  const statedTotal = validationChecks?.statedTotal ?? claim?.totalAmount ?? null;
  const totalMatches =
    computedTotal !== null && statedTotal !== null
      ? Math.abs(computedTotal - statedTotal) <= 1
      : true;
  const dateOk = Boolean(validationChecks?.dateValid ?? claim?.invoiceDate);
  const currencyOk = Boolean(validationChecks?.currencyValid ?? claim?.currency);

  const validationLead =
    validationFindings.find((f) => f.severity !== "info")?.title ??
    primaryValidation?.title ??
    "Arithmetic, date, and currency checks passed.";

  const duplicateLead =
    duplicateMatches.length > 0
      ? (duplicateFindings[0]?.title ??
        `${duplicateMatches.length} potential duplicate match${duplicateMatches.length === 1 ? "" : "es"} found.`)
      : "No duplicate claims detected.";

  const flaggedPolicyFinding = policyFindings.find((f) => f.severity !== "info");
  const policyLead =
    flaggedPolicyFinding?.title ??
    policyFindings[0]?.title ??
    "Checked against active expense policy.";

  const firstError = claimQuery.error ?? findingsQuery.error;
  const errorCause = firstError instanceof Error ? firstError.message : undefined;
  const errorRequestId =
    firstError instanceof DocketApiError ? firstError.requestId : undefined;

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>

      <PageTitle
        title="Evidence"
        subtitle={
          claim ? `${claim.vendorName ?? "Unknown vendor"} · ${claim.claimNumber}` : undefined
        }
        isMock={isFeatureMocked("claim_findings")}
      />

      {claimQuery.isError || findingsQuery.isError ? (
        <ErrorState
          message="Could not load evidence for this claim."
          cause={errorCause}
          requestId={errorRequestId}
          onRetry={() => {
            void claimQuery.refetch();
            void findingsQuery.refetch();
          }}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-10">
          <Skeleton className="h-7 w-80" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-7 w-72" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : null}

      {claim && !isLoading && !claimQuery.isError ? (
        <div className="space-y-12">
          {/* 1. Validation */}
          <section aria-labelledby="evidence-validation-heading" className="space-y-6">
            <div className="space-y-1">
              <h2
                id="evidence-validation-heading"
                className="font-mono text-meta uppercase tracking-wider text-ink-2"
              >
                Validation
              </h2>
              <p className="text-lead font-semibold text-ink">{validationLead}</p>
            </div>

            <ul aria-label="Validation checks" className="border-t border-line">
              <li className="flex flex-wrap items-baseline justify-between gap-4 border-b border-line py-3">
                <Dot
                  tone={totalMatches ? "low" : "high"}
                  label={totalMatches ? "Totals match" : "Total mismatch"}
                />
                <span className="font-mono text-meta text-ink-2 tabular-nums">
                  Recalculated{" "}
                  {formatAmount(computedTotal ?? 0, claim.currency)} vs. stated{" "}
                  {formatAmount(statedTotal ?? claim.totalAmount, claim.currency)}
                </span>
              </li>
              <li className="flex flex-wrap items-baseline justify-between gap-4 border-b border-line py-3">
                <Dot
                  tone={dateOk ? "low" : "medium"}
                  label={dateOk ? "Invoice date valid" : "Invoice date missing"}
                />
                <span className="font-mono text-meta text-ink-2">
                  {claim.invoiceDate ? formatShortDate(claim.invoiceDate) : "Not recorded"}
                </span>
              </li>
              <li className="flex flex-wrap items-baseline justify-between gap-4 border-b border-line py-3">
                <Dot
                  tone={currencyOk ? "low" : "high"}
                  label={currencyOk ? "Currency accepted" : "Unsupported currency"}
                />
                <span className="font-mono text-meta text-ink-2">{claim.currency}</span>
              </li>
              {validationFindings.map((finding) => (
                <li
                  key={finding.id}
                  className="flex flex-wrap items-baseline justify-between gap-4 border-b border-line py-3"
                >
                  <Dot
                    tone={severityDot(finding.severity).tone}
                    label={severityDot(finding.severity).label}
                  />
                  <span className="text-body text-ink-2">{finding.explanation}</span>
                </li>
              ))}
            </ul>
          </section>

          <Hairline />

          {/* 2. Duplicates */}
          <section aria-labelledby="evidence-duplicates-heading" className="space-y-6">
            <div className="space-y-1">
              <h2
                id="evidence-duplicates-heading"
                className="font-mono text-meta uppercase tracking-wider text-ink-2"
              >
                Duplicates
              </h2>
              <p className="text-lead font-semibold text-ink">{duplicateLead}</p>
            </div>

            {duplicateMatches.length === 0 ? (
              <Empty
                message="No duplicate claims matched."
                detail="Fingerprint and fuzzy vendor comparisons were clear."
              />
            ) : (
              <div className="space-y-8">
                {duplicateMatches.map((match) => {
                  const rows = buildDuplicateRows(claim, match);
                  return (
                    <div
                      key={match.matchedClaimId}
                      className="space-y-4 border-t border-line pt-6"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-4">
                        <div className="flex items-center gap-4">
                          <Dot
                            tone={match.matchType === "exact" ? "high" : "medium"}
                            label={
                              match.matchType === "exact" ? "Exact duplicate" : "Fuzzy match"
                            }
                          />
                          <span className="font-mono text-meta text-ink-2 tabular-nums">
                            {formatConfidence(match.similarityScore)} similarity
                          </span>
                        </div>
                        <TextLink asChild arrow="right">
                          <Link
                            to="/claims/$claimId"
                            params={{ claimId: match.matchedClaimId }}
                          >
                            {match.matchedClaimNumber}
                          </Link>
                        </TextLink>
                      </div>

                      <div className="overflow-x-auto">
                        <table className="w-full border-collapse text-left">
                          <thead>
                            <tr className="border-b border-line font-mono text-meta text-ink-2">
                              <th scope="col" className="py-2 pr-4 font-normal">
                                Field
                              </th>
                              <th scope="col" className="py-2 pr-4 font-normal">
                                Current ({claim.claimNumber})
                              </th>
                              <th scope="col" className="py-2 font-normal">
                                Matched ({match.matchedClaimNumber})
                              </th>
                            </tr>
                          </thead>
                          <tbody>
                            {rows.map((row) => (
                              <tr key={row.key} className="border-b border-line text-body text-ink">
                                <th
                                  scope="row"
                                  className="py-2.5 pr-4 font-normal text-ink-2"
                                >
                                  {row.label}
                                </th>
                                <td className="py-2.5 pr-4 font-mono text-meta tabular-nums">
                                  <DiffCell
                                    currentText={row.currentText}
                                    matchedText={row.matchedText}
                                    side="current"
                                  />
                                </td>
                                <td className="py-2.5 font-mono text-meta tabular-nums">
                                  <DiffCell
                                    currentText={row.currentText}
                                    matchedText={row.matchedText}
                                    side="matched"
                                  />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <Hairline />

          {/* 3. Policy */}
          <section aria-labelledby="evidence-policy-heading" className="space-y-6">
            <div className="space-y-1">
              <h2
                id="evidence-policy-heading"
                className="font-mono text-meta uppercase tracking-wider text-ink-2"
              >
                Policy
              </h2>
              <p className="text-lead font-semibold text-ink">{policyLead}</p>
            </div>

            {policyFindings.length === 0 ? (
              <Empty
                message="No policy citations recorded."
                detail="This claim has no retrieved policy chunks yet."
              />
            ) : (
              <div className="space-y-8">
                {policyFindings.map((finding) => {
                  const dot = severityDot(finding.severity);
                  return (
                    <article
                      key={finding.id}
                      id={`finding-${finding.id}`}
                      className="space-y-4 border-t border-line pt-6"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-4">
                        <h3 className="text-body font-semibold text-ink">
                          {finding.ruleName ?? finding.ruleCode ?? finding.title}
                        </h3>
                        <Dot tone={dot.tone} label={dot.label} />
                      </div>

                      <SafeMarkdown content={finding.explanation} className="text-ink-2" />

                      {finding.citations.length > 0 ? (
                        <div className="space-y-4">
                          {finding.citations.map((citation, index) => {
                            const versionCount =
                              docVersionCounts.get(citation.document.toLowerCase())?.size ?? 1;
                            const showVersionNote =
                              versionCount > 1 || citation.inForceOnClaimDate !== undefined;

                            return (
                              <blockquote
                                key={`${citation.policyId}-${citation.version}-${index}`}
                                id={`citation-${citation.policyId}`}
                                className="space-y-2 border-l border-line pl-4"
                              >
                                <p className="font-mono text-meta text-ink-2">
                                  {citation.document} · {citation.section} · p. {citation.page} · v
                                  {citation.version}
                                  {citation.effectiveDate
                                    ? ` · effective ${citation.effectiveDate}`
                                    : ""}
                                </p>
                                <HighlightedExcerpt
                                  excerpt={citation.excerpt}
                                  citedSpan={citation.citedSpan}
                                />
                                {showVersionNote ? (
                                  <p className="font-mono text-meta text-ink-2">
                                    {citation.inForceOnClaimDate === false
                                      ? "superseded on claim date"
                                      : "version in force on claim date"}
                                  </p>
                                ) : null}
                              </blockquote>
                            );
                          })}
                        </div>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      ) : null}
    </section>
  );
}
