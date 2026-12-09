import { faker } from "@faker-js/faker";
import { drop } from "@mswjs/data";
import type {
  ClaimStatus,
  DuplicateMatch,
  ExtractedField,
  PolicyCitation,
  RiskLevel,
  TraceStep,
} from "@/api/schemas";
import { db } from "@/mocks/db";

type SeedScenario =
  | "clean"
  | "exact_duplicate"
  | "fuzzy_duplicate"
  | "hotel_over_limit"
  | "math_tax_error"
  | "low_confidence_ocr"
  | "missing_required_field"
  | "conflicting_policy_rules"
  | "job_failed_after_retries"
  | "fallback_llm_used"
  | "waiting_clarification";

const SCENARIO_SEQUENCE: readonly SeedScenario[] = [
  "clean",
  "exact_duplicate",
  "fuzzy_duplicate",
  "hotel_over_limit",
  "math_tax_error",
  "low_confidence_ocr",
  "missing_required_field",
  "conflicting_policy_rules",
  "job_failed_after_retries",
  "fallback_llm_used",
  "waiting_clarification",
];

function deterministicHash(seedText: string): string {
  let h1 = 0xdeadbeef;
  let h2 = 0x41c6ce57;
  for (let i = 0; i < seedText.length; i += 1) {
    const ch = seedText.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  const partA = (h1 >>> 0).toString(16).padStart(8, "0");
  const partB = (h2 >>> 0).toString(16).padStart(8, "0");
  return `${partA}${partB}${partA}${partB}`;
}

export function buildExtractedFields(opts: {
  vendor: string | null;
  invoiceNo: string | null;
  invoiceDate: string | null;
  total: number;
  subtotal: number;
  tax: number;
  category: string;
  lowConfidence?: boolean;
}): ExtractedField[] {
  const conf = opts.lowConfidence ? 0.42 : 0.96;
  return [
    {
      key: "vendor_name",
      label: "Vendor",
      value: opts.vendor,
      confidence: opts.vendor ? conf : 0,
      bbox: { page: 1, x: 0.08, y: 0.14, width: 0.52, height: 0.05 },
      required: true,
    },
    {
      key: "invoice_number",
      label: "Invoice number",
      value: opts.invoiceNo,
      confidence: opts.invoiceNo ? (opts.lowConfidence ? 0.39 : 0.94) : 0,
      bbox: { page: 1, x: 0.62, y: 0.14, width: 0.28, height: 0.05 },
      required: true,
    },
    {
      key: "invoice_date",
      label: "Invoice date",
      value: opts.invoiceDate,
      confidence: opts.invoiceDate ? (opts.lowConfidence ? 0.46 : 0.95) : 0,
      bbox: { page: 1, x: 0.62, y: 0.21, width: 0.25, height: 0.04 },
      required: true,
    },
    {
      key: "subtotal",
      label: "Subtotal",
      value: String(opts.subtotal),
      confidence: opts.lowConfidence ? 0.68 : 0.97,
      bbox: { page: 1, x: 0.66, y: 0.66, width: 0.22, height: 0.04 },
      required: false,
    },
    {
      key: "tax_amount",
      label: "Tax",
      value: String(opts.tax),
      confidence: opts.lowConfidence ? 0.65 : 0.95,
      bbox: { page: 1, x: 0.66, y: 0.72, width: 0.22, height: 0.04 },
      required: false,
    },
    {
      key: "total_amount",
      label: "Total amount",
      value: String(opts.total),
      confidence: opts.lowConfidence ? 0.44 : 0.98,
      bbox: { page: 1, x: 0.64, y: 0.79, width: 0.26, height: 0.05 },
      required: true,
    },
    {
      key: "category",
      label: "Category",
      value: opts.category,
      confidence: 0.92,
      bbox: { page: 1, x: 0.08, y: 0.29, width: 0.34, height: 0.04 },
      required: true,
    },
  ];
}

export function buildTraceSteps(opts: {
  claimId: string;
  baseIso: string;
  usedFallback?: boolean;
  retries?: number;
  failed?: boolean;
}): TraceStep[] {
  const baseMs = Date.parse(opts.baseIso);
  const t = (offsetMs: number) => new Date(baseMs + offsetMs).toISOString();

  return [
    {
      id: `${opts.claimId}-step-1`,
      agent: "retrieve_documents",
      tool: "fetch_from_s3",
      startedAt: t(0),
      durationMs: 210,
      tokensIn: 0,
      tokensOut: 0,
      retries: 0,
      error: null,
      model: null,
      usedFallback: false,
      parallelGroup: null,
      inputPreview: `claim_id=${opts.claimId}`,
      outputPreview: "Fetched 1 PDF invoice (184 KB)",
    },
    {
      id: `${opts.claimId}-step-2`,
      agent: "ocr_extract",
      tool: "ocr_extract",
      startedAt: t(210),
      durationMs: 1420,
      tokensIn: 0,
      tokensOut: 0,
      retries: 0,
      error: null,
      model: "tesseract-5.4",
      usedFallback: false,
      parallelGroup: null,
      inputPreview: "mime=application/pdf pages=1",
      outputPreview: "Extracted 7 fields with bounding boxes",
    },
    {
      id: `${opts.claimId}-step-3`,
      agent: "validation_agent",
      tool: "lookup_rules",
      startedAt: t(1680),
      durationMs: 145,
      tokensIn: 0,
      tokensOut: 0,
      retries: 0,
      error: null,
      model: null,
      usedFallback: false,
      parallelGroup: "parallel_audit",
      inputPreview: "rules_scope=active_verified",
      outputPreview: "Checked subtotal+tax, invoice date, and numeric caps",
    },
    {
      id: `${opts.claimId}-step-4`,
      agent: "duplicate_agent",
      tool: "search_fingerprints",
      startedAt: t(1680),
      durationMs: 290,
      tokensIn: 0,
      tokensOut: 0,
      retries: 0,
      error: null,
      model: null,
      usedFallback: false,
      parallelGroup: "parallel_audit",
      inputPreview: "window_days=90 tolerance=2%",
      outputPreview: "Compared SHA-256 fingerprint and fuzzy token similarity",
    },
    {
      id: `${opts.claimId}-step-5`,
      agent: "policy_rag_agent",
      tool: "retrieve_policy",
      startedAt: t(1680),
      durationMs: opts.retries ? 3840 : 1180,
      tokensIn: opts.usedFallback ? 0 : 1240,
      tokensOut: opts.usedFallback ? 0 : 310,
      retries: opts.retries ?? 0,
      error: opts.failed
        ? "TransientProcessingError: Upstream LLM 429 rate limit exceeded after 3 retries"
        : null,
      model: opts.usedFallback ? "deterministic-fallback" : "gpt-4o-mini",
      usedFallback: Boolean(opts.usedFallback),
      parallelGroup: "parallel_audit",
      inputPreview: "faiss_top_k=5",
      outputPreview: opts.failed
        ? "Routed to dead-letter queue"
        : "Retrieved 4 policy chunks and synthesized compliance checks",
    },
    {
      id: `${opts.claimId}-step-6`,
      agent: "audit_synthesis",
      tool: "consistency_router",
      startedAt: t(2920),
      durationMs: 620,
      tokensIn: opts.usedFallback ? 0 : 880,
      tokensOut: opts.usedFallback ? 0 : 190,
      retries: 0,
      error: null,
      model: opts.usedFallback ? "deterministic-fallback" : "gpt-4o-mini",
      usedFallback: Boolean(opts.usedFallback),
      parallelGroup: null,
      inputPreview: "findings=3",
      outputPreview: "Validated risk stratification and persisted AgentFinding rows",
    },
  ];
}

let seeded = false;

export function ensureMockSeeded(force = false): void {
  if (seeded && !force) {
    return;
  }
  drop(db);
  faker.seed(20261210);
  seeded = true;

  const ananya = {
    id: "00000000-0000-0000-0000-000000000001",
    email: "ananya.mehta@docket.local",
    fullName: "Ananya Mehta",
    password: "docket123",
    role: "employee",
    isActive: true,
    createdAt: "2026-01-10T09:00:00Z",
  };
  const kabir = {
    id: "00000000-0000-0000-0000-000000000004",
    email: "kabir.sharma@docket.local",
    fullName: "Kabir Sharma",
    password: "docket123",
    role: "employee",
    isActive: true,
    createdAt: "2026-01-12T09:00:00Z",
  };
  const rohan = {
    id: "00000000-0000-0000-0000-000000000002",
    email: "rohan.kapoor@docket.local",
    fullName: "Rohan Kapoor",
    password: "docket123",
    role: "reviewer",
    isActive: true,
    createdAt: "2026-01-05T09:00:00Z",
  };
  const meera = {
    id: "00000000-0000-0000-0000-000000000003",
    email: "meera.iyer@docket.local",
    fullName: "Meera Iyer",
    password: "docket123",
    role: "admin",
    isActive: true,
    createdAt: "2026-01-01T09:00:00Z",
  };
  const users = [ananya, kabir, rohan, meera];
  for (const user of users) {
    db.user.create(user);
  }

  const travelPolicyV2 = {
    id: "10000000-0000-0000-0000-000000000001",
    title: "India Travel & Lodging Policy",
    category: "lodging",
    version: "2.1",
    effectiveDate: "2026-04-01",
    isActive: true,
    status: "indexed",
    storageKey: "policies/travel-v2.1.pdf",
    filename: "india-travel-lodging-v2.1.pdf",
    sha256Checksum: deterministicHash("india-travel-lodging-v2.1"),
    uploadedBy: meera.id,
    createdAt: "2026-03-20T10:00:00Z",
  };
  const travelPolicyV1 = {
    id: "10000000-0000-0000-0000-000000000002",
    title: "India Travel & Lodging Policy",
    category: "lodging",
    version: "1.0",
    effectiveDate: "2025-01-01",
    isActive: false,
    status: "indexed",
    storageKey: "policies/travel-v1.0.pdf",
    filename: "india-travel-lodging-v1.0.pdf",
    sha256Checksum: deterministicHash("india-travel-lodging-v1.0"),
    uploadedBy: meera.id,
    createdAt: "2025-01-01T10:00:00Z",
  };
  const mealsPolicy = {
    id: "10000000-0000-0000-0000-000000000003",
    title: "Corporate Meals & Hospitality",
    category: "meals",
    version: "1.4",
    effectiveDate: "2026-02-01",
    isActive: true,
    status: "indexed",
    storageKey: "policies/meals-v1.4.docx",
    filename: "corporate-meals-v1.4.docx",
    sha256Checksum: deterministicHash("corporate-meals-v1.4"),
    uploadedBy: meera.id,
    createdAt: "2026-01-25T10:00:00Z",
  };
  const softwarePolicy = {
    id: "10000000-0000-0000-0000-000000000004",
    title: "Software & Equipment Procurement",
    category: "software",
    version: "3.0",
    effectiveDate: "2026-06-01",
    isActive: true,
    status: "indexed",
    storageKey: "policies/software-v3.0.md",
    filename: "software-procurement-v3.0.md",
    sha256Checksum: deterministicHash("software-procurement-v3.0"),
    uploadedBy: meera.id,
    createdAt: "2026-05-20T10:00:00Z",
  };
  const policies = [travelPolicyV2, travelPolicyV1, mealsPolicy, softwarePolicy];
  for (const policy of policies) {
    db.policy.create(policy);
  }

  const rules = [
    {
      id: "20000000-0000-0000-0000-000000000001",
      policyId: travelPolicyV2.id,
      ruleCode: "LODGING_NIGHTLY_CAP_INR",
      name: "Standard hotel nightly cap",
      category: "lodging",
      maxAmount: 6000,
      currency: "INR",
      requiresReceiptOver: 500,
      approvalRoleRequired: "reviewer",
      effectiveDate: "2026-04-01",
      isVerified: true,
      isActive: true,
      conditionsJson: JSON.stringify({ per_night: true }),
      createdAt: "2026-03-20T10:05:00Z",
    },
    {
      id: "20000000-0000-0000-0000-000000000002",
      policyId: travelPolicyV2.id,
      ruleCode: "AIRFARE_DOMESTIC_CAP_INR",
      name: "Domestic economy airfare cap",
      category: "airfare",
      maxAmount: 18000,
      currency: "INR",
      requiresReceiptOver: 0,
      approvalRoleRequired: "reviewer",
      effectiveDate: "2026-04-01",
      isVerified: true,
      isActive: true,
      conditionsJson: JSON.stringify({ cabin: "economy" }),
      createdAt: "2026-03-20T10:05:00Z",
    },
    {
      id: "20000000-0000-0000-0000-000000000003",
      policyId: mealsPolicy.id,
      ruleCode: "MEALS_PER_DIEM_INR",
      name: "Individual meal limit",
      category: "meals",
      maxAmount: 1500,
      currency: "INR",
      requiresReceiptOver: 500,
      approvalRoleRequired: "reviewer",
      effectiveDate: "2026-02-01",
      isVerified: true,
      isActive: true,
      conditionsJson: JSON.stringify({ alcohol_prohibited: true }),
      createdAt: "2026-01-25T10:05:00Z",
    },
    {
      id: "20000000-0000-0000-0000-000000000004",
      policyId: mealsPolicy.id,
      ruleCode: "CLIENT_DINNER_HOSTING_INR",
      name: "Client hospitality meal ceiling",
      category: "meals",
      maxAmount: 8500,
      currency: "INR",
      requiresReceiptOver: 1000,
      approvalRoleRequired: "admin",
      effectiveDate: "2026-02-01",
      isVerified: true,
      isActive: true,
      conditionsJson: JSON.stringify({ requires_attendee_list: true }),
      createdAt: "2026-01-25T10:05:00Z",
    },
    {
      id: "20000000-0000-0000-0000-000000000005",
      policyId: softwarePolicy.id,
      ruleCode: "SOFTWARE_MONTHLY_CAP_INR",
      name: "Self-serve SaaS monthly cap",
      category: "software",
      maxAmount: 10000,
      currency: "INR",
      requiresReceiptOver: 0,
      approvalRoleRequired: "reviewer",
      effectiveDate: "2026-06-01",
      isVerified: true,
      isActive: true,
      conditionsJson: JSON.stringify({}),
      createdAt: "2026-05-20T10:05:00Z",
    },
    {
      id: "20000000-0000-0000-0000-000000000006",
      policyId: travelPolicyV2.id,
      ruleCode: "GROUND_CAB_CAP_INR",
      name: "Airport transfer limit",
      category: "ground_transport",
      maxAmount: 2500,
      currency: "INR",
      requiresReceiptOver: 300,
      approvalRoleRequired: "reviewer",
      effectiveDate: "2026-04-01",
      isVerified: false,
      isActive: true,
      conditionsJson: JSON.stringify({ extracted_draft: true }),
      createdAt: "2026-03-20T10:06:00Z",
    },
  ];
  for (const rule of rules) {
    db.rule.create(rule);
  }

  const citationLodging: PolicyCitation = {
    policyId: travelPolicyV2.id,
    document: "India Travel & Lodging Policy",
    section: "3.1 Hotel Room Caps",
    page: 4,
    version: "2.1",
    effectiveDate: "2026-04-01",
    excerpt:
      "Standard domestic hotel stays are capped at INR 6,000 per night inclusive of base tariff; higher rates require pre-approval.",
    citedSpan: "capped at INR 6,000 per night",
    inForceOnClaimDate: true,
  };

  const citationMeals: PolicyCitation = {
    policyId: mealsPolicy.id,
    document: "Corporate Meals & Hospitality",
    section: "2.2 Client Hosting vs Per Diem",
    page: 2,
    version: "1.4",
    effectiveDate: "2026-02-01",
    excerpt:
      "Individual meals are capped at INR 1,500. Client hospitality meals up to INR 8,500 require Finance Admin sign-off and an attendee list.",
    citedSpan: "capped at INR 1,500",
    inForceOnClaimDate: true,
  };

  const citationLegacyLodging: PolicyCitation = {
    policyId: travelPolicyV1.id,
    document: "India Travel & Lodging Policy",
    section: "3.1 Hotel Room Caps",
    page: 3,
    version: "1.0",
    effectiveDate: "2025-01-01",
    excerpt:
      "Historical version 1.0 permitted INR 5,000 per night prior to the April 2026 revision.",
    citedSpan: "INR 5,000 per night",
    inForceOnClaimDate: false,
  };

  let prevHash = "00000000000000000000000000000000";
  let auditSeq = 1;
  const appendAudit = (entry: {
    claimId: string | null;
    claimNumber: string | null;
    actorId: string | null;
    actorName: string | null;
    actorType: string;
    eventType: string;
    payload: Record<string, unknown>;
    createdAt: string;
  }) => {
    const hash = deterministicHash(`${prevHash}|${auditSeq}|${entry.eventType}|${entry.createdAt}`);
    db.auditEvent.create({
      id: `90000000-0000-0000-0000-${String(auditSeq).padStart(12, "0")}`,
      seq: auditSeq,
      claimId: entry.claimId,
      claimNumber: entry.claimNumber,
      actorId: entry.actorId,
      actorName: entry.actorName,
      actorType: entry.actorType,
      eventType: entry.eventType,
      payloadJson: JSON.stringify(entry.payload),
      hash,
      prevHash,
      createdAt: entry.createdAt,
    });
    prevHash = hash;
    auditSeq += 1;
  };

  const vendors = [
    "Taj Skyline Hotels",
    "ITC Maurya New Delhi",
    "IndiGo Airlines",
    "Uber India Systems",
    "Blue Tokai Coffee",
    "Amazon Web Services India",
    "Marriott Courtyard Pune",
    "Vistara Corporate",
    "Zomato Corporate",
    "Airbnb India",
  ];

  for (let idx = 1; idx <= 40; idx += 1) {
    const scenario = SCENARIO_SEQUENCE[(idx - 1) % SCENARIO_SEQUENCE.length] ?? "clean";
    const claimId = `30000000-0000-0000-0000-${String(idx).padStart(12, "0")}`;
    const claimNumber = `CLM-2026-${String(idx).padStart(4, "0")}`;
    const submitter = idx % 2 === 0 ? kabir : ananya;
    const baseDay = 1 + ((idx - 1) % 27);
    const createdAt = `2026-11-${String(baseDay).padStart(2, "0")}T09:${String((idx * 3) % 60).padStart(2, "0")}:00Z`;
    const updatedAt = `2026-11-${String(baseDay).padStart(2, "0")}T10:${String((idx * 5) % 60).padStart(2, "0")}:00Z`;
    const docId = `40000000-0000-0000-0000-${String(idx).padStart(12, "0")}`;

    let vendorName: string | null = vendors[(idx - 1) % vendors.length] ?? "Taj Skyline Hotels";
    let invoiceNumber: string | null = `INV-${202600 + idx}`;
    let invoiceDate: string | null = `2026-11-${String(baseDay).padStart(2, "0")}`;
    let category = "lodging";
    let subtotal = 4200;
    let taxAmount = 504;
    let totalAmount = 4704;
    let status: ClaimStatus = "compliant";
    let riskLevel: RiskLevel | null = "low";
    let passedQualityGate = true;
    let missingFields: string[] = [];
    let ocrConfidence: number | null = 0.96;
    let clarificationQuestion: string | null = null;
    let aiSummary = "Within verified policy limits. No duplicate candidates detected.";
    let aiConfidence = 0.95;
    let recommendedAction: "approve" | "reject" | "request_clarification" | "escalate" = "approve";
    let verdict = "Within policy limit";
    let lowConfidenceFields = false;
    let usedFallback = false;
    let jobFailed = false;

    if (scenario === "clean") {
      category = idx % 3 === 0 ? "ground_transport" : idx % 2 === 0 ? "meals" : "lodging";
      subtotal = category === "meals" ? 950 : category === "ground_transport" ? 1100 : 4400;
      taxAmount = Math.round(subtotal * 0.12);
      totalAmount = subtotal + taxAmount;
      status = "compliant";
      riskLevel = "low";
      verdict = "Compliant";
    } else if (scenario === "exact_duplicate") {
      vendorName = "Taj Skyline Hotels";
      invoiceNumber = "INV-202601";
      invoiceDate = "2026-11-01";
      subtotal = 4200;
      taxAmount = 504;
      totalAmount = 4704;
      status = "escalated";
      riskLevel = "critical";
      aiSummary = `Exact duplicate of CLM-2026-0001 (same vendor, invoice INV-202601, and fingerprint). Likely reject.`;
      aiConfidence = 0.99;
      recommendedAction = "reject";
      verdict = "Exact duplicate";
    } else if (scenario === "fuzzy_duplicate") {
      vendorName = "Taj Skyline Hotel Pvt";
      invoiceNumber = "INV-202601-R";
      invoiceDate = "2026-11-02";
      subtotal = 4250;
      taxAmount = 510;
      totalAmount = 4760;
      status = "non_compliant";
      riskLevel = "high";
      aiSummary = "Possible duplicate of CLM-2026-0001 within 2% total and 1 day invoice delta.";
      aiConfidence = 0.87;
      recommendedAction = "reject";
      verdict = "Possible duplicate";
    } else if (scenario === "hotel_over_limit") {
      vendorName = "ITC Maurya New Delhi";
      category = "lodging";
      subtotal = 16428;
      taxAmount = 1972;
      totalAmount = 18400;
      status = "non_compliant";
      riskLevel = "high";
      aiSummary = "Hotel rate exceeds the 6,000 limit. Likely reject.";
      aiConfidence = 0.93;
      recommendedAction = "reject";
      verdict = "Over hotel limit";
    } else if (scenario === "math_tax_error") {
      vendorName = "IndiGo Airlines";
      category = "airfare";
      subtotal = 11200;
      taxAmount = 1344;
      totalAmount = 14950;
      status = "non_compliant";
      riskLevel = "medium";
      aiSummary =
        "Subtotal plus tax (12,544) does not match stated total (14,950). Request clarification or reject.";
      aiConfidence = 0.91;
      recommendedAction = "request_clarification";
      verdict = "Math mismatch";
    } else if (scenario === "low_confidence_ocr") {
      vendorName = "Marriott Courtyard Pune";
      lowConfidenceFields = true;
      ocrConfidence = 0.41;
      passedQualityGate = false;
      status = "needs_manual_correction";
      riskLevel = "medium";
      aiSummary = "OCR confidence 41% fell below the 50% quality gate. Confirm extracted fields.";
      aiConfidence = 0.41;
      recommendedAction = "request_clarification";
      verdict = "Low OCR confidence";
    } else if (scenario === "missing_required_field") {
      vendorName = "Uber India Systems";
      category = "ground_transport";
      invoiceDate = null;
      invoiceNumber = null;
      missingFields = ["invoice_date", "invoice_number"];
      ocrConfidence = 0.62;
      passedQualityGate = false;
      status = "needs_manual_correction";
      riskLevel = "medium";
      aiSummary = "Invoice date and invoice number missing after extraction. Confirm before audit.";
      aiConfidence = 0.62;
      recommendedAction = "request_clarification";
      verdict = "Missing invoice date";
    } else if (scenario === "conflicting_policy_rules") {
      vendorName = "Blue Tokai Coffee";
      category = "meals";
      subtotal = 6400;
      taxAmount = 320;
      totalAmount = 6720;
      status = "escalated";
      riskLevel = "high";
      aiSummary =
        "Exceeds individual meal cap (1,500) while remaining under client hospitality limit (8,500). Escalated to Finance Admin.";
      aiConfidence = 0.78;
      recommendedAction = "escalate";
      verdict = "Conflicting policy rules";
    } else if (scenario === "job_failed_after_retries") {
      vendorName = "Amazon Web Services India";
      category = "software";
      subtotal = 7800;
      taxAmount = 1404;
      totalAmount = 9204;
      status = "processing";
      riskLevel = "medium";
      aiSummary = "Background audit job failed after 3 retries and moved to the failed-jobs queue.";
      aiConfidence = 0.5;
      recommendedAction = "escalate";
      verdict = "Job failed (DLQ)";
      jobFailed = true;
    } else if (scenario === "fallback_llm_used") {
      vendorName = "Vistara Corporate";
      category = "airfare";
      subtotal = 13200;
      taxAmount = 1584;
      totalAmount = 14784;
      status = "compliant";
      riskLevel = "low";
      usedFallback = true;
      aiSummary =
        "Primary LLM timed out; deterministic fallback verified airfare under the 18,000 cap.";
      aiConfidence = 0.84;
      recommendedAction = "approve";
      verdict = "Fallback LLM used";
    } else if (scenario === "waiting_clarification") {
      vendorName = "Zomato Corporate";
      category = "meals";
      subtotal = 2100;
      taxAmount = 105;
      totalAmount = 2205;
      status = "clarification_requested";
      riskLevel = "medium";
      clarificationQuestion =
        "Please confirm whether this dinner included external clients and list attendee names.";
      aiSummary = "Meal claim of 2,205 exceeds 1,500 individual limit; waiting on employee reply.";
      aiConfidence = 0.81;
      recommendedAction = "request_clarification";
      verdict = "Waiting on employee";
    }

    const extractedFields = buildExtractedFields({
      vendor: vendorName,
      invoiceNo: invoiceNumber,
      invoiceDate,
      total: totalAmount,
      subtotal,
      tax: taxAmount,
      category,
      lowConfidence: lowConfidenceFields,
    });

    db.claim.create({
      id: claimId,
      claimNumber,
      submitterId: submitter.id,
      submitterName: submitter.fullName,
      idempotencyKey: `seed-${claimNumber}`,
      status,
      riskLevel,
      vendorName,
      invoiceNumber,
      invoiceDate,
      currency: "INR",
      subtotal,
      taxAmount,
      totalAmount,
      category,
      department: faker.helpers.arrayElement(["Engineering", "Sales", "Operations", "Finance"]),
      description: `${category} claim for ${vendorName ?? "merchant"}`,
      fingerprint: deterministicHash(`${vendorName ?? ""}|${totalAmount}|${invoiceNumber ?? ""}`),
      passedQualityGate,
      missingFieldsJson: JSON.stringify(missingFields),
      ocrConfidence,
      clarificationQuestion,
      aiSummary,
      aiConfidence,
      recommendedAction,
      verdict,
      lineItemsJson: JSON.stringify([
        {
          id: `50000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
          description: `${vendorName ?? "Expense"} charge`,
          quantity: 1,
          unitPrice: subtotal,
          amount: subtotal,
          category,
        },
      ]),
      extractedFieldsJson: JSON.stringify(extractedFields),
      scenario,
      createdAt,
      updatedAt,
    });

    db.document.create({
      id: docId,
      claimId,
      filename: `${claimNumber.toLowerCase()}-receipt.svg`,
      contentType: "image/svg+xml",
      sizeBytes: 24800,
      sha256Checksum: deterministicHash(docId),
      storageKey: `claims/${claimId}/receipt.svg`,
      documentType: "invoice",
      createdAt,
    });

    // Validation finding
    db.finding.create({
      id: `60000000-0000-0001-0000-${String(idx).padStart(12, "0")}`,
      claimId,
      agentType: "validation",
      severity:
        scenario === "math_tax_error" || scenario === "hotel_over_limit"
          ? "violation"
          : scenario === "missing_required_field"
            ? "warning"
            : "info",
      ruleCode:
        scenario === "math_tax_error"
          ? "TOTAL_RECALCULATION_MISMATCH"
          : scenario === "hotel_over_limit"
            ? "LODGING_NIGHTLY_CAP_INR"
            : "VALIDATION_PASSED",
      title:
        scenario === "math_tax_error"
          ? "Subtotal + tax does not match claim total"
          : scenario === "hotel_over_limit"
            ? "Amount exceeds Standard hotel nightly cap"
            : "Deterministic validation checked",
      explanation:
        scenario === "math_tax_error"
          ? `Subtotal (11,200) + tax (1,344) = 12,544, differing from stated total 14,950.`
          : scenario === "hotel_over_limit"
            ? `Claimed total 18,400 INR exceeds verified cap 6,000 INR.`
            : "Required fields, arithmetic recalculations, and date range verified.",
      sourceFieldKey:
        scenario === "math_tax_error" || scenario === "hotel_over_limit" ? "total_amount" : null,
      citationsJson: JSON.stringify([]),
      extraJson: JSON.stringify({
        checks: {
          recalculatedTotal: subtotal + taxAmount,
          statedTotal: totalAmount,
          currencyValid: true,
          dateValid: invoiceDate !== null,
        },
      }),
      createdAt: updatedAt,
    });

    // Duplicate finding
    const duplicateMatches: DuplicateMatch[] =
      scenario === "exact_duplicate" || scenario === "fuzzy_duplicate"
        ? [
            {
              matchedClaimId: "30000000-0000-0000-0000-000000000001",
              matchedClaimNumber: "CLM-2026-0001",
              matchType: scenario === "exact_duplicate" ? "exact" : "fuzzy",
              similarityScore: scenario === "exact_duplicate" ? 1 : 0.89,
              vendorName: "Taj Skyline Hotels",
              invoiceNumber: "INV-202601",
              invoiceDate: "2026-11-01",
              totalAmount: 4704,
              currency: "INR",
              differences: [
                {
                  field: "vendorName",
                  label: "Vendor",
                  currentValue: vendorName ?? "—",
                  matchedValue: "Taj Skyline Hotels",
                  differs: scenario === "fuzzy_duplicate",
                },
                {
                  field: "invoiceNumber",
                  label: "Invoice no.",
                  currentValue: invoiceNumber ?? "—",
                  matchedValue: "INV-202601",
                  differs: scenario === "fuzzy_duplicate",
                },
                {
                  field: "invoiceDate",
                  label: "Date",
                  currentValue: invoiceDate ?? "—",
                  matchedValue: "2026-11-01",
                  differs: scenario === "fuzzy_duplicate",
                },
                {
                  field: "totalAmount",
                  label: "Amount",
                  currentValue: String(totalAmount),
                  matchedValue: "4704",
                  differs: scenario === "fuzzy_duplicate",
                },
              ],
            },
          ]
        : [];

    db.finding.create({
      id: `60000000-0000-0002-0000-${String(idx).padStart(12, "0")}`,
      claimId,
      agentType: "duplicate",
      severity:
        scenario === "exact_duplicate"
          ? "critical"
          : scenario === "fuzzy_duplicate"
            ? "warning"
            : "info",
      ruleCode:
        scenario === "exact_duplicate"
          ? "EXACT_DUPLICATE_CLAIM"
          : scenario === "fuzzy_duplicate"
            ? "FUZZY_DUPLICATE_CANDIDATE"
            : "NO_DUPLICATES_FOUND",
      title:
        scenario === "exact_duplicate"
          ? "Exact duplicate of CLM-2026-0001"
          : scenario === "fuzzy_duplicate"
            ? "Possible duplicate of CLM-2026-0001"
            : "No duplicate claims detected",
      explanation:
        duplicateMatches.length > 0
          ? "Matches earlier claim CLM-2026-0001 on vendor, date window, and total."
          : "No exact fingerprint or fuzzy duplicate candidates matched.",
      sourceFieldKey: duplicateMatches.length > 0 ? "invoice_number" : null,
      citationsJson: JSON.stringify([]),
      extraJson: JSON.stringify({ matches: duplicateMatches }),
      createdAt: updatedAt,
    });

    // Policy RAG finding
    const citations =
      scenario === "conflicting_policy_rules" || scenario === "waiting_clarification"
        ? [citationMeals]
        : [citationLodging, citationLegacyLodging];

    db.finding.create({
      id: `60000000-0000-0003-0000-${String(idx).padStart(12, "0")}`,
      claimId,
      agentType: "policy_rag",
      severity:
        scenario === "hotel_over_limit"
          ? "violation"
          : scenario === "conflicting_policy_rules" || scenario === "waiting_clarification"
            ? "warning"
            : "info",
      ruleCode:
        scenario === "conflicting_policy_rules" ? "RULE_CONFLICT_MEALS_CLIENT" : "POLICY_RAG_CHECK",
      title:
        scenario === "hotel_over_limit"
          ? "Nightly hotel rate exceeds Section 3.1 limit"
          : scenario === "conflicting_policy_rules"
            ? "Ambiguity between individual meal cap and client hosting cap"
            : "Policy compliance verified against active handbook",
      explanation:
        scenario === "hotel_over_limit"
          ? "Claimed lodging exceeds the INR 6,000 cap under India Travel & Lodging Policy v2.1."
          : scenario === "conflicting_policy_rules"
            ? "Receipt lacks an attendee list to qualify for the INR 8,500 client hospitality exception."
            : "Retrieved policy chunks align with the claim category and effective date.",
      sourceFieldKey: "total_amount",
      citationsJson: JSON.stringify(citations),
      extraJson: JSON.stringify({
        ruleName:
          scenario === "hotel_over_limit"
            ? "Domestic lodging rate cap"
            : scenario === "conflicting_policy_rules"
              ? "Hospitality exception rule"
              : "Standard policy check",
      }),
      createdAt: updatedAt,
    });

    // Trace
    db.trace.create({
      claimId,
      threadId: `claim-${claimId}-run1`,
      totalDurationMs: jobFailed ? 5680 : usedFallback ? 4210 : 3540,
      totalTokens: usedFallback ? 0 : 2620,
      totalCostInr: usedFallback ? 0 : 0.88,
      stepsJson: JSON.stringify(
        buildTraceSteps({
          claimId,
          baseIso: createdAt,
          usedFallback,
          retries: jobFailed ? 3 : usedFallback ? 1 : 0,
          failed: jobFailed,
        }),
      ),
    });

    // Jobs
    db.job.create({
      id: `70000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
      jobType: "claim_processing",
      targetId: claimId,
      targetLabel: claimNumber,
      status: jobFailed ? "failed" : "completed",
      attempts: jobFailed ? 3 : usedFallback ? 2 : 1,
      maxRetries: 3,
      error: jobFailed
        ? "TransientProcessingError: Upstream LLM 429 rate limit exceeded after 3 retries"
        : null,
      agent: jobFailed || usedFallback ? "policy_rag" : "synthesis",
      latencyMs: jobFailed ? 5680 : 3540,
      tokens: usedFallback ? 0 : 2620,
      costInr: usedFallback ? 0 : 0.88,
      usedFallback,
      createdAt,
      updatedAt,
    });

    appendAudit({
      claimId,
      claimNumber,
      actorId: submitter.id,
      actorName: submitter.fullName,
      actorType: "user",
      eventType: "claim.created",
      payload: { claimNumber, totalAmount, currency: "INR", category },
      createdAt,
    });

    if (scenario === "waiting_clarification") {
      db.decision.create({
        id: `80000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
        claimId,
        reviewerId: rohan.id,
        reviewerName: rohan.fullName,
        action: "request_clarification",
        previousStatus: "needs_information",
        newStatus: "clarification_requested",
        notes: clarificationQuestion,
        correctedFieldsJson: null,
        createdAt: updatedAt,
      });

      db.notification.create({
        id: `a0000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
        recipientId: submitter.id,
        claimId,
        claimNumber,
        eventType: "claim.clarification_requested",
        message: `${claimNumber} (${vendorName}) needs clarification before review.`,
        question: clarificationQuestion,
        isRead: false,
        createdAt: updatedAt,
      });

      appendAudit({
        claimId,
        claimNumber,
        actorId: rohan.id,
        actorName: rohan.fullName,
        actorType: "user",
        eventType: "review.decision_recorded",
        payload: { action: "request_clarification", notes: clarificationQuestion },
        createdAt: updatedAt,
      });
    } else if (scenario === "low_confidence_ocr" || scenario === "missing_required_field") {
      db.notification.create({
        id: `a0000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
        recipientId: submitter.id,
        claimId,
        claimNumber,
        eventType: "claim.needs_manual_correction",
        message: `${claimNumber} paused at the extraction quality gate.`,
        question: null,
        isRead: false,
        createdAt: updatedAt,
      });
    }

    if (idx <= 5) {
      db.chatMessage.create({
        id: `b0000000-0000-0000-0000-${String(idx).padStart(12, "0")}`,
        claimId,
        role: "assistant",
        content: aiSummary,
        citationsJson: JSON.stringify(citations.slice(0, 1)),
        createdAt: updatedAt,
      });
    }
  }

  db.evalRun.create({
    id: "c0000000-0000-0000-0000-000000000001",
    datasetName: "docket-golden-q4-2026 (120 claims)",
    runDate: "2026-12-08T14:30:00Z",
    duplicatePrecision: 0.94,
    duplicateRecall: 0.91,
    routingAccuracy: 0.88,
    medianLatencySec: 14,
    costPerClaimInr: 0.9,
    status: "completed",
    progressPercent: 100,
  });
}
