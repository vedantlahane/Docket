import type { components } from "@/api/generated/schema";
import {
  type AuditEvent,
  AuditEventSchema,
  type BoundingBox,
  type ClaimDetail,
  ClaimDetailSchema,
  type ClaimDocument,
  ClaimDocumentSchema,
  type ClaimList,
  ClaimListSchema,
  type ClaimSummary,
  type DuplicateFieldDiff,
  type DuplicateMatch,
  type ExtractedField,
  type Finding,
  FindingSchema,
  type Notification,
  NotificationSchema,
  type PolicyCitation,
  type PolicyDoc,
  PolicyDocSchema,
  type PolicyIngestionResult,
  PolicyIngestionResultSchema,
  type PolicySearchOut,
  PolicySearchOutSchema,
  type ReviewDecisionOut,
  ReviewDecisionOutSchema,
  type ReviewQueueList,
  ReviewQueueListSchema,
  type Rule,
  RuleSchema,
  type UserOut,
  UserOutSchema,
} from "@/api/schemas";

type BackendUser = components["schemas"]["UserOut"];
type BackendClaimSummary = components["schemas"]["ClaimSummaryOut"];
type BackendClaimDetail = components["schemas"]["ClaimDetailOut"];
type BackendClaimDocument = components["schemas"]["ClaimDocumentOut"];
type BackendFinding = components["schemas"]["AgentFindingOut"];
type BackendReviewDecision = components["schemas"]["ReviewDecisionOut"];
type BackendReviewQueueList = components["schemas"]["ReviewQueueListOut"];
type BackendPolicy = components["schemas"]["PolicyOut"];
type BackendPolicySearch = components["schemas"]["PolicySearchOut"];
type BackendPolicyIngestion = components["schemas"]["PolicyIngestionResultOut"];
type BackendRule = components["schemas"]["PolicyRuleOut"];
type BackendAuditEvent = components["schemas"]["AuditEventOut"];
type BackendNotification = components["schemas"]["NotificationOut"];

function toNumber(val: string | number | null | undefined, fallback = 0): number {
  if (val === null || val === undefined || val === "") {
    return fallback;
  }
  const n = typeof val === "number" ? val : Number(val);
  return Number.isFinite(n) ? n : fallback;
}

export function mapUser(raw: BackendUser): UserOut {
  return UserOutSchema.parse({
    id: raw.id,
    email: raw.email,
    fullName: raw.full_name,
    role: raw.role,
    isActive: raw.is_active,
    createdAt: raw.created_at,
  });
}

export function mapDocument(raw: BackendClaimDocument): ClaimDocument {
  return ClaimDocumentSchema.parse({
    id: raw.id,
    claimId: raw.claim_id,
    filename: raw.filename,
    contentType: raw.content_type,
    sizeBytes: raw.size_bytes,
    sha256Checksum: raw.sha256_checksum,
    storageKey: raw.storage_key,
    documentType: raw.document_type,
    createdAt: raw.created_at,
  });
}

function mapClaimSummary(raw: BackendClaimSummary): ClaimSummary {
  const ext = raw as unknown as Record<string, unknown>;
  const submitterNameRaw = ext.submitter_name ?? ext.submitterName;
  const aiSummaryRaw = ext.ai_summary ?? ext.aiSummary;
  const aiConfRaw = ext.ai_confidence ?? ext.aiConfidence;
  const recActionRaw = ext.recommended_action ?? ext.recommendedAction;
  const verdictRaw = ext.verdict;
  const recommendedAction =
    recActionRaw === "approve" ||
    recActionRaw === "reject" ||
    recActionRaw === "request_clarification" ||
    recActionRaw === "escalate"
      ? recActionRaw
      : null;

  return {
    id: raw.id,
    claimNumber: raw.claim_number,
    submitterId: raw.submitter_id,
    submitterName:
      typeof submitterNameRaw === "string" && submitterNameRaw.trim()
        ? submitterNameRaw
        : raw.submitter_id.slice(0, 8),
    status: raw.status,
    riskLevel: raw.risk_level,
    vendorName: raw.vendor_name,
    invoiceNumber: raw.invoice_number,
    invoiceDate: raw.invoice_date,
    currency: raw.currency,
    totalAmount: toNumber(raw.total_amount),
    category: raw.category,
    aiSummary: typeof aiSummaryRaw === "string" ? aiSummaryRaw : null,
    aiConfidence: typeof aiConfRaw === "number" ? aiConfRaw : null,
    recommendedAction,
    verdict: typeof verdictRaw === "string" ? verdictRaw : null,
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  };
}

export function mapClaimList(raw: components["schemas"]["ClaimListOut"]): ClaimList {
  return ClaimListSchema.parse({
    items: raw.items.map(mapClaimSummary),
    total: raw.total,
    limit: raw.limit,
    offset: raw.offset,
    nextCursor: raw.offset + raw.items.length < raw.total ? String(raw.offset + raw.limit) : null,
  });
}

const EXTRACTED_FIELD_LABELS: Record<string, string> = {
  vendor_name: "Vendor",
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  currency: "Currency",
  subtotal: "Subtotal",
  tax_amount: "Tax",
  total_amount: "Total amount",
  category: "Category",
};

function parseOptionalBbox(raw: unknown): BoundingBox | null {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const obj = raw as Record<string, unknown>;
  const page = typeof obj.page === "number" ? obj.page : Number(obj.page);
  const x = typeof obj.x === "number" ? obj.x : Number(obj.x);
  const y = typeof obj.y === "number" ? obj.y : Number(obj.y);
  const width = typeof obj.width === "number" ? obj.width : Number(obj.width);
  const height = typeof obj.height === "number" ? obj.height : Number(obj.height);
  if (
    !Number.isInteger(page) ||
    page < 1 ||
    ![x, y, width, height].every((v) => Number.isFinite(v) && v >= 0 && v <= 1)
  ) {
    return null;
  }
  return { page, x, y, width, height };
}

export function mapClaimDetail(raw: BackendClaimDetail): ClaimDetail {
  const ext = raw as unknown as Record<string, unknown>;
  const latestExtract = raw.extracted_records?.[raw.extracted_records.length - 1];
  const missingSet = new Set(latestExtract?.missing_fields ?? []);
  const confidence = latestExtract?.confidence_score ?? null;
  const fieldConfidences =
    (latestExtract?.normalized_payload?.field_confidences as Record<string, number> | undefined) ??
    undefined;
  const fieldBboxes =
    (latestExtract?.normalized_payload?.field_bboxes as Record<string, unknown> | undefined) ??
    undefined;

  const rawStoredFields = ext.extracted_fields as
    | Array<{
        field_key?: string;
        key?: string;
        label?: string;
        value?: string | null;
        confidence?: number;
        bbox_json?: unknown;
        bbox?: unknown;
      }>
    | undefined;
  const storedByKey = new Map(
    (rawStoredFields ?? []).map((item) => [item.field_key ?? item.key ?? "", item]),
  );

  const extractedFields: ExtractedField[] = Object.entries(EXTRACTED_FIELD_LABELS).map(
    ([key, label]) => {
      const stored = storedByKey.get(key);
      const payloadVal = latestExtract?.normalized_payload?.[key];
      const fallbackVal = ext[key];
      const resolved = stored?.value ?? payloadVal ?? fallbackVal ?? null;
      const storedConf =
        typeof stored?.confidence === "number"
          ? stored.confidence
          : typeof fieldConfidences?.[key] === "number"
            ? fieldConfidences[key]
            : undefined;
      const bbox =
        parseOptionalBbox(stored?.bbox_json ?? stored?.bbox ?? fieldBboxes?.[key]) ?? null;

      return {
        key,
        label: stored?.label ?? label,
        value: resolved !== null && resolved !== undefined ? String(resolved) : null,
        confidence: missingSet.has(key) ? 0 : (storedConf ?? confidence ?? 0.85),
        bbox,
        required: ["vendor_name", "invoice_date", "total_amount", "category", "currency"].includes(
          key,
        ),
      };
    },
  );

  const departmentRaw = ext.department;
  const clarificationRaw = ext.clarification_question ?? ext.clarificationQuestion;

  return ClaimDetailSchema.parse({
    ...mapClaimSummary(raw),
    idempotencyKey: raw.idempotency_key,
    subtotal: toNumber(raw.subtotal),
    taxAmount: toNumber(raw.tax_amount),
    description: raw.description,
    department: typeof departmentRaw === "string" ? departmentRaw : null,
    fingerprint: raw.fingerprint,
    passedQualityGate:
      latestExtract?.passed_quality_gate ?? raw.status !== "needs_manual_correction",
    missingFields: latestExtract?.missing_fields ?? [],
    ocrConfidence: confidence,
    clarificationQuestion: typeof clarificationRaw === "string" ? clarificationRaw : null,
    lineItems: (raw.line_items ?? []).map((item) => ({
      id: item.id,
      description: item.description,
      quantity: toNumber(item.quantity, 1),
      unitPrice: toNumber(item.unit_price),
      amount: toNumber(item.amount),
      category: item.category,
    })),
    documents: (raw.documents ?? []).map(mapDocument),
    extractedFields,
  });
}

function mapCitations(rawCitations: Record<string, unknown>[] | undefined): PolicyCitation[] {
  return (rawCitations ?? []).map((item) => ({
    policyId: String(item.policy_id ?? item.policyId ?? ""),
    document: String(item.policy_title ?? item.document ?? "Policy document"),
    section: String(item.section ?? "General"),
    page: toNumber((item.page_number ?? item.page) as number | string | undefined, 1),
    version: String(item.version ?? "1.0"),
    effectiveDate: String(item.effective_date ?? item.effectiveDate ?? ""),
    excerpt: String(item.excerpt ?? item.content ?? ""),
    citedSpan:
      typeof (item.cited_span ?? item.citedSpan) === "string"
        ? String(item.cited_span ?? item.citedSpan)
        : undefined,
    chunkId: item.chunk_id
      ? String(item.chunk_id)
      : item.chunkId
        ? String(item.chunkId)
        : undefined,
    inForceOnClaimDate:
      typeof (item.in_force_on_claim_date ?? item.inForceOnClaimDate) === "boolean"
        ? Boolean(item.in_force_on_claim_date ?? item.inForceOnClaimDate)
        : undefined,
  }));
}

function mapDuplicateDifferences(rawDiffs: unknown): DuplicateFieldDiff[] {
  if (!Array.isArray(rawDiffs)) {
    return [];
  }
  const allowedFields = new Set(["vendorName", "invoiceNumber", "invoiceDate", "totalAmount"]);
  const diffs: DuplicateFieldDiff[] = [];
  for (const item of rawDiffs) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const field = String(rec.field ?? "");
    if (!allowedFields.has(field)) continue;
    diffs.push({
      field: field as DuplicateFieldDiff["field"],
      label: String(rec.label ?? field),
      currentValue: String(rec.currentValue ?? rec.current_value ?? "—"),
      matchedValue: String(rec.matchedValue ?? rec.matched_value ?? "—"),
      differs: Boolean(rec.differs),
    });
  }
  return diffs;
}

export function mapFinding(raw: BackendFinding): Finding {
  const rawRecord = raw as unknown as Record<string, unknown>;
  const out = raw.structured_output ?? {};
  const citations = mapCitations(raw.citations);
  const sourceFieldKey =
    typeof rawRecord.source_field_key === "string"
      ? rawRecord.source_field_key
      : typeof rawRecord.sourceFieldKey === "string"
        ? rawRecord.sourceFieldKey
        : null;

  if (raw.agent_type === "validation") {
    return FindingSchema.parse({
      id: raw.id,
      claimId: raw.claim_id,
      agentType: "validation",
      severity: raw.severity,
      ruleCode: raw.rule_code,
      title: raw.title,
      explanation: raw.explanation,
      sourceFieldKey,
      createdAt: raw.created_at,
      citations,
      checks: {
        recalculatedTotal:
          out.computed_total !== undefined ? toNumber(String(out.computed_total)) : null,
        statedTotal: out.claimed_total !== undefined ? toNumber(String(out.claimed_total)) : null,
        currencyValid: raw.rule_code !== "REQUIRED_FIELDS_MISSING",
        dateValid: raw.rule_code !== "FUTURE_INVOICE_DATE",
      },
    });
  }

  if (raw.agent_type === "duplicate") {
    const rawMatches = Array.isArray(out.matches)
      ? (out.matches as Record<string, unknown>[])
      : null;
    const matches: DuplicateMatch[] = rawMatches
      ? rawMatches
          .filter((m) => m.matched_claim_id || m.matchedClaimId)
          .map((m) => ({
            matchedClaimId: String(m.matched_claim_id ?? m.matchedClaimId),
            matchedClaimNumber: String(m.matched_claim_number ?? m.matchedClaimNumber ?? ""),
            matchType: (m.match_type ?? m.matchType) === "exact" ? "exact" : "fuzzy",
            similarityScore: toNumber(
              (m.similarity_score ?? m.similarityScore) as number | string | undefined,
              0.9,
            ),
            vendorName:
              typeof (m.vendor_name ?? m.vendorName) === "string"
                ? String(m.vendor_name ?? m.vendorName)
                : null,
            invoiceNumber:
              typeof (m.invoice_number ?? m.invoiceNumber) === "string"
                ? String(m.invoice_number ?? m.invoiceNumber)
                : null,
            invoiceDate:
              typeof (m.invoice_date ?? m.invoiceDate) === "string"
                ? String(m.invoice_date ?? m.invoiceDate)
                : null,
            totalAmount: toNumber(
              (m.total_amount ?? m.totalAmount) as number | string | undefined,
              0,
            ),
            currency: String(m.currency ?? "INR"),
            differences: mapDuplicateDifferences(m.differences),
          }))
      : out.matched_claim_id && out.matched_claim_number
        ? [
            {
              matchedClaimId: String(out.matched_claim_id),
              matchedClaimNumber: String(out.matched_claim_number),
              matchType: out.match_type === "exact" ? "exact" : "fuzzy",
              similarityScore: toNumber(out.similarity_score as number | string | undefined, 0.9),
              vendorName:
                typeof (out.matched_vendor_name ?? out.vendor_name) === "string"
                  ? String(out.matched_vendor_name ?? out.vendor_name)
                  : null,
              invoiceNumber:
                typeof (out.matched_invoice_number ?? out.invoice_number) === "string"
                  ? String(out.matched_invoice_number ?? out.invoice_number)
                  : null,
              invoiceDate:
                typeof (out.matched_invoice_date ?? out.invoice_date) === "string"
                  ? String(out.matched_invoice_date ?? out.invoice_date)
                  : null,
              totalAmount: toNumber(
                (out.matched_total_amount ?? out.total_amount) as number | string | undefined,
                0,
              ),
              currency: String(out.matched_currency ?? out.currency ?? "INR"),
              differences: mapDuplicateDifferences(out.differences),
            },
          ]
        : [];

    return FindingSchema.parse({
      id: raw.id,
      claimId: raw.claim_id,
      agentType: "duplicate",
      severity: raw.severity,
      ruleCode: raw.rule_code,
      title: raw.title,
      explanation: raw.explanation,
      sourceFieldKey,
      createdAt: raw.created_at,
      citations,
      matches,
    });
  }

  if (raw.agent_type === "synthesis") {
    return FindingSchema.parse({
      id: raw.id,
      claimId: raw.claim_id,
      agentType: "synthesis",
      severity: raw.severity,
      ruleCode: raw.rule_code,
      title: raw.title,
      explanation: raw.explanation,
      sourceFieldKey,
      createdAt: raw.created_at,
      citations,
      hasRuleConflict: Boolean(out.has_rule_conflict),
    });
  }

  return FindingSchema.parse({
    id: raw.id,
    claimId: raw.claim_id,
    agentType: "policy_rag",
    severity: raw.severity,
    ruleCode: raw.rule_code,
    title: raw.title,
    explanation: raw.explanation,
    sourceFieldKey,
    ruleName: typeof out.rule_name === "string" ? out.rule_name : null,
    createdAt: raw.created_at,
    citations,
  });
}

export function mapDecision(raw: BackendReviewDecision): ReviewDecisionOut {
  return ReviewDecisionOutSchema.parse({
    id: raw.id,
    claimId: raw.claim_id,
    reviewerId: raw.reviewer_id,
    reviewerName: raw.reviewer_name ?? undefined,
    action: raw.action,
    previousStatus: raw.previous_status,
    newStatus: raw.new_status,
    notes: raw.notes,
    correctedFields: raw.corrected_fields,
    createdAt: raw.created_at,
  });
}

export function mapReviewQueue(raw: BackendReviewQueueList): ReviewQueueList {
  return ReviewQueueListSchema.parse({
    items: raw.items.map((item) => {
      const ext = item as unknown as Record<string, unknown>;
      const submitterNameRaw = ext.submitter_name ?? ext.submitterName;
      const verdictRaw = ext.verdict;
      return {
        id: item.id,
        claimNumber: item.claim_number,
        submitterId: item.submitter_id,
        submitterName:
          typeof submitterNameRaw === "string" && submitterNameRaw.trim()
            ? submitterNameRaw
            : item.submitter_id.slice(0, 8),
        status: item.status,
        riskLevel: item.risk_level,
        vendorName: item.vendor_name,
        totalAmount: toNumber(item.total_amount),
        currency: item.currency,
        category: item.category,
        verdict:
          typeof verdictRaw === "string" && verdictRaw.trim()
            ? verdictRaw
            : item.status.replaceAll("_", " "),
        createdAt: item.created_at,
        updatedAt: item.updated_at,
      };
    }),
    total: raw.total,
    limit: raw.limit,
    offset: raw.offset,
    nextCursor: raw.offset + raw.items.length < raw.total ? String(raw.offset + raw.limit) : null,
  });
}

export function mapPolicy(raw: BackendPolicy): PolicyDoc {
  return PolicyDocSchema.parse({
    id: raw.id,
    title: raw.title,
    category: raw.category,
    version: raw.version,
    effectiveDate: raw.effective_date,
    isActive: raw.is_active,
    status: raw.status,
    ingestionStage: raw.ingestion_stage,
    ingestionError: raw.ingestion_error ?? null,
    storageKey: raw.storage_key,
    filename: raw.filename,
    sha256Checksum: raw.sha256_checksum,
    uploadedBy: raw.uploaded_by,
    createdAt: raw.created_at,
  });
}

export function mapRule(raw: BackendRule): Rule {
  return RuleSchema.parse({
    id: raw.id,
    policyId: raw.policy_id,
    ruleCode: raw.rule_code,
    name: raw.name,
    category: raw.category,
    maxAmount: raw.max_amount !== null ? toNumber(raw.max_amount) : null,
    currency: raw.currency,
    requiresReceiptOver:
      raw.requires_receipt_over !== null ? toNumber(raw.requires_receipt_over) : null,
    approvalRoleRequired: raw.approval_role_required,
    effectiveDate: raw.effective_date,
    isVerified: raw.is_verified,
    isActive: raw.is_active,
    conditionsJson: raw.conditions_json ?? {},
    createdAt: raw.created_at,
  });
}

export function mapPolicySearch(raw: BackendPolicySearch): PolicySearchOut {
  return PolicySearchOutSchema.parse({
    query: raw.query,
    hits: raw.hits.map((hit) => ({
      chunkId: hit.chunk_id,
      policyId: hit.policy_id,
      policyTitle: hit.policy_title,
      version: hit.version,
      category: hit.category,
      effectiveDate: hit.effective_date,
      section: hit.section,
      pageNumber: hit.page_number,
      score: hit.score,
      content: hit.content,
    })),
  });
}

export function mapPolicyIngestion(raw: BackendPolicyIngestion): PolicyIngestionResult {
  return PolicyIngestionResultSchema.parse({
    policyId: raw.policy_id,
    title: raw.title,
    version: raw.version,
    status: raw.status,
    pagesExtracted: raw.pages_extracted,
    chunksIndexed: raw.chunks_indexed,
    extractedRules: (raw.extracted_rules ?? []).map(mapRule),
  });
}

export function mapAuditEvent(raw: BackendAuditEvent): AuditEvent {
  return AuditEventSchema.parse({
    id: raw.id,
    claimId: raw.claim_id,
    claimNumber: raw.claim_number ?? null,
    actorId: raw.actor_id,
    actorName: raw.actor_name ?? null,
    actorType: raw.actor_type,
    eventType: raw.event_type,
    payload: raw.payload ?? {},
    hash: raw.hash ?? "unverified",
    prevHash: raw.prev_hash ?? "unverified",
    createdAt: raw.created_at,
  });
}

export function mapNotification(raw: BackendNotification): Notification {
  return NotificationSchema.parse({
    id: raw.id,
    recipientId: raw.recipient_id,
    claimId: raw.claim_id,
    claimNumber: raw.claim_number ?? null,
    eventType: raw.event_type,
    message: raw.message,
    question: raw.question ?? null,
    isRead: raw.is_read,
    createdAt: raw.created_at,
  });
}
