import {
  HttpResponse,
  type HttpResponseResolver,
  http,
  type PathParams,
  passthrough,
  sse,
} from "msw";
import { type FeatureKey, isFeatureMocked } from "@/api/features";
import {
  AskWhyInSchema,
  BatchApproveInSchema,
  ClaimCreateInSchema,
  ClarificationReplyInSchema,
  FailureSimulationConfigSchema,
  LoginInSchema,
  ManualCorrectionInSchema,
  PolicySearchInSchema,
  RegisterInSchema,
  ReviewDecisionInSchema,
  RuleCreateInSchema,
  RuleUpdateInSchema,
} from "@/api/schemas";
import { mockRuntimeControls, waitMockDelay } from "@/mocks/config";
import { db } from "@/mocks/db";
import { buildExtractedFields, buildTraceSteps, ensureMockSeeded } from "@/mocks/seed";

const pendingPolicyIngestion = new Map<string, "extracting" | "chunking" | "embedding">();

async function extractMultipartFields(
  request: Request,
  defaultFilename: string,
): Promise<{
  fields: Record<string, string>;
  filename: string;
  contentType: string;
  sizeBytes: number;
}> {
  const fields: Record<string, string> = {};
  let filename = defaultFilename;
  let contentType = "application/pdf";
  let sizeBytes = 12400;

  try {
    const formData = await request.clone().formData();
    formData.forEach((value, key) => {
      if (typeof value === "string") {
        fields[key] = value;
      } else if (key === "file" && value && typeof value === "object" && "name" in value) {
        filename = String(value.name || defaultFilename);
        contentType = String(("type" in value ? value.type : "") || "application/pdf");
        sizeBytes = Number("size" in value ? value.size : 12400) || 12400;
      }
    });
  } catch {
    const rawText = await request.text().catch(() => "");
    const nameMatch = /filename="([^"]+)"/i.exec(rawText);
    if (nameMatch?.[1]) {
      filename = nameMatch[1];
    }
    const typeMatch = /Content-Type:\s*([^\r\n;]+)/i.exec(rawText);
    if (typeMatch?.[1]) {
      contentType = typeMatch[1].trim();
    }
    const fieldRegex =
      /name="([^"]+)"(?:;\s*filename="[^"]*")?\r?\n(?:[^\r\n]+\r?\n)*\r?\n([^\r\n-][^\r\n]*)/g;
    for (const match of rawText.matchAll(fieldRegex)) {
      const key = match[1];
      const val = match[2];
      if (key && key !== "file" && val !== undefined) {
        fields[key] = val.trim();
      }
    }
    sizeBytes = Math.max(1024, rawText.length);
  }

  return { fields, filename, contentType, sizeBytes };
}

function isMessyDocumentName(filename: string): boolean {
  return /blur|messy|low[-_]?ocr|illegible|poor/i.test(filename);
}

function inferVendorFromFilename(filename: string, fallbackCategory: string): string {
  const lower = filename.toLowerCase();
  if (lower.includes("oberoi")) return "Oberoi Trident Mumbai";
  if (lower.includes("indigo")) return "IndiGo Airlines";
  if (lower.includes("tokai") || lower.includes("coffee")) return "Blue Tokai Coffee";
  if (lower.includes("taj")) return "Taj Mahal Palace Hotel";
  if (lower.includes("aws")) return "Amazon Web Services India";
  const base = filename
    .replace(/\.[^.]+$/, "")
    .replace(/[-_]+/g, " ")
    .replace(/\b(blurry|messy|scan|invoice|receipt)\b/gi, "")
    .trim();
  if (base.length >= 2) {
    return base
      .split(/\s+/)
      .map((part) => (part[0] ? part[0].toUpperCase() + part.slice(1) : part))
      .join(" ");
  }
  return fallbackCategory === "lodging" ? "Metro Stay Hotel" : "Acme Commercial Services";
}

function evaluateAndRecordClaimAudit(claimId: string) {
  const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
  if (!claim) return null;

  const existingFindings = db.finding.findMany({ where: { claimId: { equals: claimId } } });
  for (const item of existingFindings) {
    db.finding.delete({ where: { id: { equals: item.id } } });
  }
  const existingTrace = db.trace.findFirst({ where: { claimId: { equals: claimId } } });
  if (existingTrace) {
    db.trace.delete({ where: { claimId: { equals: claimId } } });
  }

  const now = new Date().toISOString();
  const isLodgingViolation = claim.category === "lodging" && claim.totalAmount > 6000;
  const subtotalPlusTax = Math.round((claim.subtotal + claim.taxAmount) * 100) / 100;
  const hasMathMismatch = claim.subtotal > 0 && Math.abs(subtotalPlusTax - claim.totalAmount) > 1;

  db.finding.create({
    id: `${claimId}-f-val`,
    claimId,
    agentType: "validation",
    severity: hasMathMismatch ? "violation" : "info",
    ruleCode: hasMathMismatch ? "TOTAL_RECALCULATION_MISMATCH" : "VALIDATION_PASSED",
    title: hasMathMismatch ? "Invoice arithmetic mismatch" : "Arithmetic and date check passed",
    explanation: hasMathMismatch
      ? `Subtotal plus tax (${subtotalPlusTax}) does not match stated total (${claim.totalAmount}).`
      : "Subtotal, GST, and invoice total reconcile cleanly.",
    sourceFieldKey: "total_amount",
    citationsJson: "[]",
    extraJson: JSON.stringify({
      checks: {
        recalculatedTotal: subtotalPlusTax,
        statedTotal: claim.totalAmount,
        currencyValid: true,
        dateValid: Boolean(claim.invoiceDate),
      },
    }),
    createdAt: now,
  });

  db.finding.create({
    id: `${claimId}-f-dup`,
    claimId,
    agentType: "duplicate",
    severity: "info",
    ruleCode: "NO_DUPLICATES_FOUND",
    title: "No duplicate claims detected",
    explanation: "No exact fingerprint or fuzzy duplicate candidates matched.",
    sourceFieldKey: null,
    citationsJson: "[]",
    extraJson: JSON.stringify({ matches: [] }),
    createdAt: now,
  });

  db.finding.create({
    id: `${claimId}-f-pol`,
    claimId,
    agentType: "policy_rag",
    severity: isLodgingViolation ? "violation" : "info",
    ruleCode: isLodgingViolation ? "POL-LODGE-6K" : "POLICY_RAG_CHECK",
    title: isLodgingViolation ? "Over domestic hotel limit" : "Policy compliance verified",
    explanation: isLodgingViolation
      ? `Hotel total of ${claim.totalAmount} exceeds the INR 6,000 nightly lodging cap.`
      : "Retrieved policy chunks align with the claim category and effective date.",
    sourceFieldKey: "total_amount",
    citationsJson: JSON.stringify([
      {
        policyId: "10000000-0000-0000-0000-000000000001",
        document: "India Travel & Lodging Policy",
        section: "3.1 Hotel Room Caps",
        page: 4,
        version: "2.1",
        effectiveDate: "2026-04-01",
        excerpt:
          "Standard domestic hotel stays are capped at INR 6,000 per night inclusive of base tariff; higher rates require pre-approval.",
        citedSpan: "capped at INR 6,000 per night",
        inForceOnClaimDate: true,
      },
    ]),
    extraJson: JSON.stringify({
      ruleName: isLodgingViolation ? "Domestic lodging rate cap" : "Standard policy check",
    }),
    createdAt: now,
  });

  const status = isLodgingViolation || hasMathMismatch ? "non_compliant" : "compliant";
  const riskLevel = isLodgingViolation || hasMathMismatch ? "high" : "low";
  const recommendedAction = isLodgingViolation || hasMathMismatch ? "reject" : "approve";
  const aiConfidence = isLodgingViolation ? 0.94 : 0.97;
  const verdict = isLodgingViolation
    ? "Over hotel limit"
    : hasMathMismatch
      ? "Tax math error"
      : "Within policy";
  const aiSummary = isLodgingViolation
    ? "Hotel rate exceeds the 6,000 limit. Likely reject."
    : hasMathMismatch
      ? "Subtotal and tax do not equal claimed total."
      : "All checks passed cleanly against active policy.";

  const updated = db.claim.update({
    where: { id: { equals: claimId } },
    data: {
      status,
      riskLevel,
      recommendedAction,
      aiConfidence,
      verdict,
      aiSummary,
      scenario: isLodgingViolation ? "hotel_over_limit" : "clean",
      updatedAt: now,
    },
  });

  const steps = buildTraceSteps({ claimId, baseIso: now });
  db.trace.create({
    claimId,
    threadId: `thread-${claimId.slice(0, 8)}`,
    totalDurationMs: steps.reduce((acc, step) => acc + step.durationMs, 0),
    totalTokens: steps.reduce((acc, step) => acc + step.tokensIn + step.tokensOut, 0),
    totalCostInr: 0.85,
    stepsJson: JSON.stringify(steps),
  });

  return updated;
}

function errorJson(status: number, code: string, message: string) {
  return HttpResponse.json(
    {
      error: {
        code,
        message,
        request_id: `mock_${Date.now().toString(36)}`,
      },
    },
    { status },
  );
}

function gateFeature<Params extends PathParams = PathParams>(
  feature: FeatureKey,
  resolver: HttpResponseResolver<Params>,
): HttpResponseResolver<Params> {
  return (info) => {
    if (mockRuntimeControls.enforceFeatureFlags && !isFeatureMocked(feature)) {
      return passthrough();
    }
    return resolver(info);
  };
}

function decodeJwtClaims(token: string): { sub?: string; role?: string } | null {
  const parts = token.split(".");
  if (parts.length !== 3 || !parts[1]) {
    return null;
  }
  try {
    const base64 = parts[1].replaceAll("-", "+").replaceAll("_", "/");
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
    return JSON.parse(atob(padded)) as { sub?: string; role?: string };
  } catch {
    return null;
  }
}

function getRequestUser(request: Request) {
  ensureMockSeeded();
  const auth = request.headers.get("Authorization");
  if (!auth?.toLowerCase().startsWith("bearer ")) {
    return null;
  }
  const token = auth.slice(7).trim();
  if (token.startsWith("mock-jwt:")) {
    const userId = token.slice("mock-jwt:".length);
    return db.user.findFirst({ where: { id: { equals: userId } } });
  }
  const claims = decodeJwtClaims(token);
  if (claims?.sub) {
    const existing = db.user.findFirst({ where: { id: { equals: claims.sub } } });
    if (existing) {
      return existing;
    }
    if (claims.role === "admin" || claims.role === "reviewer" || claims.role === "employee") {
      return {
        id: claims.sub,
        email: "session@docket.local",
        fullName: "Authenticated User",
        password: "",
        role: claims.role,
        isActive: true,
        createdAt: new Date().toISOString(),
      };
    }
  }
  return db.user.findFirst({ where: { id: { equals: token } } });
}

async function applyFaultMiddleware(): Promise<Response | null> {
  await waitMockDelay();
  if (mockRuntimeControls.timeoutRate > 0 && Math.random() < mockRuntimeControls.timeoutRate) {
    return errorJson(504, "GATEWAY_TIMEOUT", "Upstream mock request timed out.");
  }
  if (mockRuntimeControls.errorRate > 0 && Math.random() < mockRuntimeControls.errorRate) {
    return errorJson(500, "INTERNAL_ERROR", "Simulated transient server error.");
  }
  return null;
}

function parseJson<T>(raw: string | null | undefined, fallback: T): T {
  if (!raw) {
    return fallback;
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function formatClaimSummary(c: ReturnType<typeof db.claim.getAll>[number]) {
  return {
    id: c.id,
    claimNumber: c.claimNumber,
    submitterId: c.submitterId,
    submitterName: c.submitterName,
    status: c.status,
    riskLevel: c.riskLevel,
    vendorName: c.vendorName,
    invoiceNumber: c.invoiceNumber,
    invoiceDate: c.invoiceDate,
    currency: c.currency,
    totalAmount: c.totalAmount,
    category: c.category,
    aiSummary: c.aiSummary,
    aiConfidence: c.aiConfidence,
    recommendedAction: c.recommendedAction,
    verdict: c.verdict,
    createdAt: c.createdAt,
    updatedAt: c.updatedAt,
  };
}

function formatClaimDetail(c: ReturnType<typeof db.claim.getAll>[number]) {
  const docs = db.document.findMany({ where: { claimId: { equals: c.id } } });
  return {
    ...formatClaimSummary(c),
    idempotencyKey: c.idempotencyKey,
    subtotal: c.subtotal,
    taxAmount: c.taxAmount,
    description: c.description,
    department: c.department,
    fingerprint: c.fingerprint,
    passedQualityGate: c.passedQualityGate,
    missingFields: parseJson<string[]>(c.missingFieldsJson, []),
    ocrConfidence: c.ocrConfidence,
    clarificationQuestion: c.clarificationQuestion,
    lineItems: parseJson<unknown[]>(c.lineItemsJson, []),
    documents: docs.map((d) => ({
      id: d.id,
      claimId: d.claimId,
      filename: d.filename,
      contentType: d.contentType,
      sizeBytes: d.sizeBytes,
      sha256Checksum: d.sha256Checksum,
      storageKey: d.storageKey,
      documentType: d.documentType,
      createdAt: d.createdAt,
    })),
    extractedFields: parseJson<unknown[]>(c.extractedFieldsJson, []),
  };
}

function escapeXml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function appendMockAudit(opts: {
  claimId: string | null;
  claimNumber: string | null;
  actorId: string | null;
  actorName: string | null;
  actorType: string;
  eventType: string;
  payload: Record<string, unknown>;
}) {
  const all = db.auditEvent.getAll().sort((a, b) => a.seq - b.seq);
  const last = all[all.length - 1];
  const seq = last ? last.seq + 1 : 1;
  const prevHash = last ? last.hash : "00000000000000000000000000000000";
  const createdAt = new Date().toISOString();
  const hash = `${seq.toString(16).padStart(8, "0")}${Date.now().toString(16).padStart(8, "0")}abcdef1234567890`;
  db.auditEvent.create({
    id: `90000000-0000-0000-0000-${String(seq).padStart(12, "0")}`,
    seq,
    claimId: opts.claimId,
    claimNumber: opts.claimNumber,
    actorId: opts.actorId,
    actorName: opts.actorName,
    actorType: opts.actorType,
    eventType: opts.eventType,
    payloadJson: JSON.stringify(opts.payload),
    hash,
    prevHash,
    createdAt,
  });
}

const QUEUE_STATUSES = new Set([
  "needs_manual_correction",
  "compliant",
  "needs_information",
  "non_compliant",
  "escalated",
]);

const RISK_ORDER: Record<string, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

export const handlers = [
  http.post(
    "*/api/v1/auth/login",
    gateFeature("auth", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const parsed = LoginInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid login.",
        );
      }
      const user = db.user.findFirst({
        where: { email: { equals: parsed.data.email.trim().toLowerCase() } },
      });
      if (!user || user.password !== parsed.data.password) {
        return errorJson(401, "AUTHENTICATION_ERROR", "Invalid email or password.");
      }
      return HttpResponse.json({
        accessToken: `mock-jwt:${user.id}`,
        tokenType: "bearer",
        expiresInSeconds: 3600,
        user: {
          id: user.id,
          email: user.email,
          fullName: user.fullName,
          role: user.role,
          isActive: user.isActive,
          createdAt: user.createdAt,
        },
      });
    }),
  ),

  http.post(
    "*/api/v1/auth/register",
    gateFeature("auth", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const parsed = RegisterInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid registration input.",
        );
      }
      const email = parsed.data.email.trim().toLowerCase();
      if (db.user.findFirst({ where: { email: { equals: email } } })) {
        return errorJson(409, "CONFLICT", `A user with email '${email}' already exists.`);
      }
      const created = db.user.create({
        id: crypto.randomUUID(),
        email,
        fullName: parsed.data.fullName.trim(),
        password: parsed.data.password,
        role: "employee",
        isActive: true,
        createdAt: new Date().toISOString(),
      });
      return HttpResponse.json(
        {
          id: created.id,
          email: created.email,
          fullName: created.fullName,
          role: created.role,
          isActive: created.isActive,
          createdAt: created.createdAt,
        },
        { status: 201 },
      );
    }),
  ),

  http.get(
    "*/api/v1/auth/bootstrap-status",
    gateFeature("auth", async () => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const existingAdmin = db.user.findFirst({ where: { role: { equals: "admin" } } });
      const adminExists = Boolean(existingAdmin);
      return HttpResponse.json({
        adminExists,
        bootstrapAvailable: !adminExists,
      });
    }),
  ),

  http.post(
    "*/api/v1/auth/bootstrap-admin",
    gateFeature("auth", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const parsed = RegisterInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid input.",
        );
      }
      const existingAdmin = db.user.findFirst({ where: { role: { equals: "admin" } } });
      if (existingAdmin) {
        return errorJson(
          403,
          "AUTHORIZATION_ERROR",
          "An administrator account already exists; use admin user provisioning instead.",
        );
      }
      const email = parsed.data.email.trim().toLowerCase();
      if (db.user.findFirst({ where: { email: { equals: email } } })) {
        return errorJson(409, "CONFLICT", "An account with that email already exists.");
      }
      const user = db.user.create({
        id: crypto.randomUUID(),
        email,
        fullName: parsed.data.fullName,
        password: parsed.data.password,
        role: "admin",
        isActive: true,
        createdAt: new Date().toISOString(),
      });
      return HttpResponse.json(
        {
          id: user.id,
          email: user.email,
          fullName: user.fullName,
          role: user.role,
          isActive: user.isActive,
          createdAt: user.createdAt,
        },
        { status: 201 },
      );
    }),
  ),

  http.get(
    "*/api/v1/auth/me",
    gateFeature("auth", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      return HttpResponse.json({
        id: user.id,
        email: user.email,
        fullName: user.fullName,
        role: user.role,
        isActive: user.isActive,
        createdAt: user.createdAt,
      });
    }),
  ),

  http.post(
    "*/api/v1/auth/users",
    gateFeature("rbac", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Only admins may provision users.");
      }
      const body = (await request.json()) as {
        email?: string;
        fullName?: string;
        full_name?: string;
        password?: string;
        role?: string;
      };
      const email = String(body.email ?? "new@docket.local")
        .trim()
        .toLowerCase();
      if (db.user.findFirst({ where: { email: { equals: email } } })) {
        return errorJson(409, "CONFLICT", `A user with email '${email}' already exists.`);
      }
      const created = db.user.create({
        id: crypto.randomUUID(),
        email,
        fullName: String(body.fullName ?? body.full_name ?? "New User"),
        password: String(body.password ?? "docket123"),
        role: String(body.role ?? "employee"),
        isActive: true,
        createdAt: new Date().toISOString(),
      });
      return HttpResponse.json(
        {
          id: created.id,
          email: created.email,
          fullName: created.fullName,
          role: created.role,
          isActive: created.isActive,
          createdAt: created.createdAt,
        },
        { status: 201 },
      );
    }),
  ),

  http.post(
    "*/api/v1/auth/refresh",
    gateFeature("auth", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Refresh token cookie is missing.");
      return HttpResponse.json({
        accessToken: `mock-jwt:${user.id}`,
        tokenType: "bearer",
        expiresInSeconds: 3600,
        user: {
          id: user.id,
          email: user.email,
          fullName: user.fullName,
          role: user.role,
          isActive: user.isActive,
          createdAt: user.createdAt,
        },
      });
    }),
  ),

  http.post(
    "*/api/v1/auth/logout",
    gateFeature("auth", async () => {
      await waitMockDelay();
      return new HttpResponse(null, { status: 204 });
    }),
  ),

  http.get(
    "*/api/v1/claims",
    gateFeature("claim_list_detail", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const url = new URL(request.url);
      const status = url.searchParams.get("status");
      const category = url.searchParams.get("category");
      const limit = Number(url.searchParams.get("limit") ?? "20");
      const offset = Number(url.searchParams.get("offset") ?? "0");

      let items = db.claim.getAll();
      if (user.role === "employee") {
        items = items.filter((c) => c.submitterId === user.id);
      }
      if (status) {
        items = items.filter((c) => c.status === status);
      }
      if (category) {
        items = items.filter((c) => c.category === category);
      }
      items.sort((a, b) => b.createdAt.localeCompare(a.createdAt));

      const total = items.length;
      const sliced = items.slice(offset, offset + limit).map(formatClaimSummary);
      return HttpResponse.json({
        items: sliced,
        total,
        limit,
        offset,
        nextCursor: offset + sliced.length < total ? String(offset + limit) : null,
      });
    }),
  ),

  http.post(
    "*/api/v1/claims",
    gateFeature("claim_submit", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const idempotencyKey = request.headers.get("Idempotency-Key");
      if (idempotencyKey) {
        const existing = db.claim.findFirst({
          where: { submitterId: { equals: user.id }, idempotencyKey: { equals: idempotencyKey } },
        });
        if (existing) {
          return HttpResponse.json(formatClaimDetail(existing), { status: 200 });
        }
      }

      const parsed = ClaimCreateInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid claim.",
        );
      }

      const count = db.claim.count() + 1;
      const id = crypto.randomUUID();
      const claimNumber = `CLM-2026-${String(count).padStart(4, "0")}`;
      const now = new Date().toISOString();
      const fallbackSub =
        parsed.data.subtotal > 0
          ? parsed.data.subtotal
          : Math.round((parsed.data.totalAmount / 1.18) * 100) / 100;
      const fallbackTax =
        parsed.data.taxAmount > 0
          ? parsed.data.taxAmount
          : Math.round((parsed.data.totalAmount - fallbackSub) * 100) / 100;
      const initialFields = buildExtractedFields({
        vendor: parsed.data.vendorName ?? null,
        invoiceNo: parsed.data.invoiceNumber ?? null,
        invoiceDate: parsed.data.invoiceDate ?? null,
        total: parsed.data.totalAmount,
        subtotal: fallbackSub,
        tax: fallbackTax,
        category: parsed.data.category,
      });
      const created = db.claim.create({
        id,
        claimNumber,
        submitterId: user.id,
        submitterName: user.fullName,
        idempotencyKey: idempotencyKey ?? null,
        status: "submitted",
        riskLevel: null,
        vendorName: parsed.data.vendorName ?? null,
        invoiceNumber: parsed.data.invoiceNumber ?? null,
        invoiceDate: parsed.data.invoiceDate ?? null,
        currency: parsed.data.currency,
        subtotal: fallbackSub,
        taxAmount: fallbackTax,
        totalAmount: parsed.data.totalAmount,
        category: parsed.data.category,
        department: parsed.data.department ?? null,
        description: parsed.data.description ?? null,
        fingerprint: null,
        passedQualityGate: true,
        missingFieldsJson: "[]",
        ocrConfidence: 0.94,
        clarificationQuestion: null,
        aiSummary: null,
        aiConfidence: null,
        recommendedAction: null,
        verdict: null,
        lineItemsJson: JSON.stringify(
          (parsed.data.lineItems ?? []).map((item) => ({
            id: crypto.randomUUID(),
            description: item.description,
            quantity: item.quantity,
            unitPrice: item.unitPrice,
            amount: item.amount,
            category: item.category ?? null,
          })),
        ),
        extractedFieldsJson: JSON.stringify(initialFields),
        scenario: "clean",
        createdAt: now,
        updatedAt: now,
      });

      appendMockAudit({
        claimId: id,
        claimNumber,
        actorId: user.id,
        actorName: user.fullName,
        actorType: "user",
        eventType: "claim.created",
        payload: { claimNumber, totalAmount: created.totalAmount },
      });

      return HttpResponse.json(formatClaimDetail(created), { status: 201 });
    }),
  ),

  http.get(
    "*/api/v1/claims/:claimId",
    gateFeature("claim_list_detail", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const claim = db.claim.findFirst({ where: { id: { equals: String(params.claimId) } } });
      if (!claim) return errorJson(404, "NOT_FOUND", "Claim not found.");
      if (user.role === "employee" && claim.submitterId !== user.id) {
        return errorJson(403, "AUTHORIZATION_ERROR", "You may only view your own claims.");
      }
      return HttpResponse.json(formatClaimDetail(claim));
    }),
  ),

  http.post(
    "*/api/v1/claims/:claimId/documents",
    gateFeature("claim_submit", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const claimId = String(params.claimId);
      const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (!claim) return errorJson(404, "NOT_FOUND", "Claim not found.");

      const { fields, filename, contentType, sizeBytes } = await extractMultipartFields(
        request,
        "receipt.pdf",
      );
      const docType = fields.document_type || "invoice";

      const doc = db.document.create({
        id: crypto.randomUUID(),
        claimId,
        filename,
        contentType,
        sizeBytes,
        sha256Checksum: crypto.randomUUID().replaceAll("-", ""),
        storageKey: `claims/${claimId}/${filename}`,
        documentType: docType,
        createdAt: new Date().toISOString(),
      });

      const isMessy = isMessyDocumentName(filename);
      const derivedVendor = claim.vendorName ?? inferVendorFromFilename(filename, claim.category);
      const derivedInvNo =
        claim.invoiceNumber ??
        (isMessy
          ? `OBR-${claim.id.slice(0, 4).toUpperCase()}`
          : `INV-${claim.id.slice(0, 6).toUpperCase()}`);
      const derivedDate = claim.invoiceDate ?? (isMessy ? null : "2026-12-08");
      const subtotal =
        claim.subtotal > 0 ? claim.subtotal : Math.round((claim.totalAmount / 1.18) * 100) / 100;
      const taxAmount =
        claim.taxAmount > 0
          ? claim.taxAmount
          : Math.round((claim.totalAmount - subtotal) * 100) / 100;
      const extracted = buildExtractedFields({
        vendor: derivedVendor,
        invoiceNo: derivedInvNo,
        invoiceDate: derivedDate,
        total: claim.totalAmount,
        subtotal,
        tax: taxAmount,
        category: claim.category,
        lowConfidence: isMessy,
      });

      if (isMessy) {
        db.claim.update({
          where: { id: { equals: claimId } },
          data: {
            vendorName: derivedVendor,
            invoiceNumber: derivedInvNo,
            invoiceDate: derivedDate,
            subtotal,
            taxAmount,
            passedQualityGate: false,
            ocrConfidence: 0.41,
            missingFieldsJson: JSON.stringify(derivedDate ? [] : ["invoice_date"]),
            status: "needs_manual_correction",
            riskLevel: "medium",
            verdict: "Needs field verification",
            aiSummary:
              "Extraction confidence fell below the quality gate. Confirm the highlighted fields.",
            extractedFieldsJson: JSON.stringify(extracted),
            scenario: "low_confidence_ocr",
            updatedAt: new Date().toISOString(),
          },
        });
      } else {
        db.claim.update({
          where: { id: { equals: claimId } },
          data: {
            vendorName: derivedVendor,
            invoiceNumber: derivedInvNo,
            invoiceDate: derivedDate,
            subtotal,
            taxAmount,
            passedQualityGate: true,
            ocrConfidence: 0.96,
            missingFieldsJson: "[]",
            extractedFieldsJson: JSON.stringify(extracted),
          },
        });
        evaluateAndRecordClaimAudit(claimId);
      }

      return HttpResponse.json(doc, { status: 201 });
    }),
  ),

  http.delete(
    "*/api/v1/claims/:claimId/documents/:documentId",
    gateFeature("claim_submit", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const claimId = String(params.claimId);
      const docId = String(params.documentId);
      const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (!claim) return errorJson(404, "NOT_FOUND", "Claim not found.");
      if (claim.submitterId !== user.id && user.role !== "admin") {
        return errorJson(
          403,
          "AUTHORIZATION_ERROR",
          "Only the claim submitter or an admin may remove documents.",
        );
      }
      if (
        claim.status !== "submitted" &&
        claim.status !== "needs_manual_correction" &&
        claim.status !== "clarification_requested"
      ) {
        return errorJson(
          409,
          "INVALID_STATE_TRANSITION",
          `Cannot remove documents while claim is in '${claim.status}' status.`,
        );
      }
      const deleted = db.document.delete({
        where: { id: { equals: docId }, claimId: { equals: claimId } },
      });
      if (!deleted) return errorJson(404, "NOT_FOUND", "Document not found.");
      return HttpResponse.json({ deleted: true, id: docId, claimId });
    }),
  ),

  http.get(
    "*/api/v1/documents/:documentId",
    gateFeature("document_retrieval", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const doc = db.document.findFirst({ where: { id: { equals: String(params.documentId) } } });
      if (!doc) return errorJson(404, "NOT_FOUND", "Document not found.");
      const claim = db.claim.findFirst({ where: { id: { equals: doc.claimId } } });
      if (claim && user.role === "employee" && claim.submitterId !== user.id) {
        return errorJson(403, "AUTHORIZATION_ERROR", "Not authorized to view this document.");
      }

      const vendor = escapeXml(claim?.vendorName ?? "Vendor Name");
      const inv = escapeXml(claim?.invoiceNumber ?? "INV-MISSING");
      const invDate = escapeXml(claim?.invoiceDate ?? "Date missing");
      const cat = escapeXml(claim?.category ?? "expense");
      const sub = String(claim?.subtotal ?? 0);
      const tax = String(claim?.taxAmount ?? 0);
      const tot = String(claim?.totalAmount ?? 0);

      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="1000" viewBox="0 0 800 1000">
      <rect width="800" height="1000" fill="#FAFAF7"/>
      <rect x="32" y="32" width="736" height="936" fill="none" stroke="#E7E7E1" stroke-width="2"/>
      <text x="64" y="100" font-family="monospace" font-size="14" fill="#5E5E59">TAX INVOICE</text>
      <text x="64" y="175" font-family="sans-serif" font-size="24" font-weight="600" fill="#121211">${vendor}</text>
      <text x="500" y="175" font-family="monospace" font-size="18" fill="#121211">${inv}</text>
      <text x="500" y="235" font-family="monospace" font-size="16" fill="#5E5E59">${invDate}</text>
      <text x="64" y="320" font-family="sans-serif" font-size="16" fill="#5E5E59">Category: ${cat}</text>
      <line x1="64" y1="360" x2="736" y2="360" stroke="#E7E7E1" stroke-width="1"/>
      <text x="64" y="420" font-family="sans-serif" font-size="16" fill="#121211">Expense item</text>
      <text x="530" y="420" font-family="monospace" font-size="16" fill="#121211">INR ${sub}</text>
      <line x1="64" y1="620" x2="736" y2="620" stroke="#E7E7E1" stroke-width="1"/>
      <text x="440" y="690" font-family="sans-serif" font-size="16" fill="#5E5E59">Subtotal</text>
      <text x="530" y="690" font-family="monospace" font-size="16" fill="#121211">INR ${sub}</text>
      <text x="440" y="750" font-family="sans-serif" font-size="16" fill="#5E5E59">Tax</text>
      <text x="530" y="750" font-family="monospace" font-size="16" fill="#121211">INR ${tax}</text>
      <text x="440" y="825" font-family="sans-serif" font-size="20" font-weight="600" fill="#121211">Total</text>
      <text x="515" y="825" font-family="monospace" font-size="22" font-weight="600" fill="#121211">INR ${tot}</text>
    </svg>`;

      return new HttpResponse(svg, {
        status: 200,
        headers: {
          "Content-Type": "image/svg+xml",
          "Content-Disposition": `inline; filename="${doc.filename}"`,
        },
      });
    }),
  ),

  http.post(
    "*/api/v1/claims/:claimId/process",
    gateFeature("claim_submit", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      const claim = db.claim.findFirst({ where: { id: { equals: String(params.claimId) } } });
      if (!claim) return errorJson(404, "NOT_FOUND", "Claim not found.");

      const updated = !claim.passedQualityGate
        ? db.claim.update({
            where: { id: { equals: claim.id } },
            data: {
              status: "needs_manual_correction",
              riskLevel: "medium",
              updatedAt: new Date().toISOString(),
            },
          })
        : evaluateAndRecordClaimAudit(claim.id);
      return HttpResponse.json(updated ? formatClaimDetail(updated) : null);
    }),
  ),

  sse("*/api/v1/claims/:claimId/stream", ({ params, client }) => {
    if (mockRuntimeControls.enforceFeatureFlags && !isFeatureMocked("sse_stream")) {
      client.close();
      return;
    }
    ensureMockSeeded();
    const claimId = String(params.claimId);
    const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
    const stepMs = mockRuntimeControls.maxLatencyMs > 0 ? 350 : 10;
    const pause = () => new Promise((resolve) => setTimeout(resolve, stepMs));

    const send = (payload: Record<string, unknown>) => {
      client.send({ data: JSON.stringify({ claimId, ...payload }) });
    };

    void (async () => {
      send({
        stage: "reading",
        agents: { validation: "pending", duplicate: "pending", policy_rag: "pending" },
        retryCount: 0,
        maxRetries: 3,
        message: "Reading receipt and normalizing invoice fields.",
      });
      await pause();

      if (claim?.description?.includes("[simulate-error]")) {
        send({
          stage: "error",
          agents: { validation: "failed", duplicate: "pending", policy_rag: "pending" },
          retryCount: 3,
          maxRetries: 3,
          message: "Processing failed after retries.",
          error: "OCR extraction worker did not respond.",
        });
        client.close();
        return;
      }

      if (claim && !claim.passedQualityGate) {
        send({
          stage: "quality_gate",
          agents: { validation: "pending", duplicate: "pending", policy_rag: "pending" },
          retryCount: 0,
          maxRetries: 3,
          message: "Extraction confidence below threshold.",
          claimStatus: "needs_manual_correction",
        });
        client.close();
        return;
      }

      send({
        stage: "checking",
        agents: { validation: "running", duplicate: "running", policy_rag: "running" },
        retryCount: 0,
        maxRetries: 3,
        message: "Running parallel validation, duplicate, and policy checks.",
      });
      await pause();

      send({
        stage: "checking",
        agents: { validation: "done", duplicate: "running", policy_rag: "running" },
        retryCount: 0,
        maxRetries: 3,
        message: "Validation finished.",
      });
      await pause();

      if (mockRuntimeControls.failureSimulation.enabled) {
        send({
          stage: "checking",
          agents: {
            validation: "done",
            duplicate: "done",
            policy_rag:
              mockRuntimeControls.failureSimulation.agent === "policy_rag" ? "retrying" : "done",
          },
          retryCount: 2,
          maxRetries: 3,
          message: "Retrying (2/3)",
        });
        await pause();
      } else {
        send({
          stage: "checking",
          agents: { validation: "done", duplicate: "done", policy_rag: "running" },
          retryCount: 0,
          maxRetries: 3,
          message: "Duplicate check finished.",
        });
        await pause();
      }

      send({
        stage: "deciding",
        agents: { validation: "done", duplicate: "done", policy_rag: "done" },
        retryCount: 0,
        maxRetries: 3,
        message: "Synthesizing findings and routing.",
      });
      await pause();

      send({
        stage: "done",
        agents: { validation: "done", duplicate: "done", policy_rag: "done" },
        retryCount: 0,
        maxRetries: 3,
        message: "Audit complete.",
        claimStatus: claim?.status ?? "compliant",
      });
      client.close();
    })();
  }),

  http.get(
    "*/api/v1/claims/:claimId/findings",
    gateFeature("claim_findings", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const findings = db.finding.findMany({
        where: { claimId: { equals: String(params.claimId) } },
      });
      return HttpResponse.json(
        findings.map((f) => {
          const extra = parseJson<Record<string, unknown>>(f.extraJson, {});
          return {
            id: f.id,
            claimId: f.claimId,
            agentType: f.agentType,
            severity: f.severity,
            ruleCode: f.ruleCode,
            title: f.title,
            explanation: f.explanation,
            sourceFieldKey: f.sourceFieldKey,
            citations: parseJson<unknown[]>(f.citationsJson, []),
            createdAt: f.createdAt,
            ...extra,
          };
        }),
      );
    }),
  ),

  http.get(
    "*/api/v1/claims/:claimId/trace",
    gateFeature("workflow_trace", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const claimId = String(params.claimId);
      const trace = db.trace.findFirst({ where: { claimId: { equals: claimId } } });
      if (!trace) {
        if (mockRuntimeControls.enforceFeatureFlags && !isFeatureMocked("claim_list_detail")) {
          const steps = buildTraceSteps({ claimId, baseIso: new Date().toISOString() });
          return HttpResponse.json({
            claimId,
            threadId: `thread-${claimId.slice(0, 8)}`,
            totalDurationMs: steps.reduce((acc, step) => acc + step.durationMs, 0),
            totalTokens: steps.reduce((acc, step) => acc + step.tokensIn + step.tokensOut, 0),
            totalCostInr: 0.85,
            steps,
          });
        }
        return errorJson(404, "NOT_FOUND", "Trace not found.");
      }
      return HttpResponse.json({
        claimId: trace.claimId,
        threadId: trace.threadId,
        totalDurationMs: trace.totalDurationMs,
        totalTokens: trace.totalTokens,
        totalCostInr: trace.totalCostInr,
        steps: parseJson<unknown[]>(trace.stepsJson, []),
      });
    }),
  ),

  http.post(
    "*/api/v1/claims/:claimId/resume",
    gateFeature("manual_correction_resume", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const parsed = ManualCorrectionInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid correction.",
        );
      }
      const claimId = String(params.claimId);
      const existing = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (!existing) return errorJson(404, "NOT_FOUND", "Claim not found.");

      const nextVendor = parsed.data.vendorName ?? existing.vendorName;
      const nextInv = parsed.data.invoiceNumber ?? existing.invoiceNumber;
      const nextDate = parsed.data.invoiceDate ?? existing.invoiceDate ?? "2026-12-08";
      const nextCurrency = parsed.data.currency ?? existing.currency;
      const nextSubtotal = parsed.data.subtotal ?? existing.subtotal;
      const nextTax = parsed.data.taxAmount ?? existing.taxAmount;
      const nextTotal = parsed.data.totalAmount ?? existing.totalAmount;
      const nextCategory = parsed.data.category ?? existing.category;
      const refreshedFields = buildExtractedFields({
        vendor: nextVendor,
        invoiceNo: nextInv,
        invoiceDate: nextDate,
        total: nextTotal,
        subtotal: nextSubtotal,
        tax: nextTax,
        category: nextCategory,
      });

      db.claim.update({
        where: { id: { equals: claimId } },
        data: {
          vendorName: nextVendor,
          invoiceNumber: nextInv,
          invoiceDate: nextDate,
          currency: nextCurrency,
          subtotal: nextSubtotal,
          taxAmount: nextTax,
          totalAmount: nextTotal,
          category: nextCategory,
          passedQualityGate: true,
          missingFieldsJson: "[]",
          ocrConfidence: 0.97,
          extractedFieldsJson: JSON.stringify(refreshedFields),
          updatedAt: new Date().toISOString(),
        },
      });
      const updated = parsed.data.requeueProcessing
        ? evaluateAndRecordClaimAudit(claimId)
        : db.claim.findFirst({ where: { id: { equals: claimId } } });
      appendMockAudit({
        claimId,
        claimNumber: existing.claimNumber,
        actorId: user.id,
        actorName: user.fullName,
        actorType: "user",
        eventType: "claim.manual_correction_resumed",
        payload: parsed.data,
      });
      return HttpResponse.json(updated ? formatClaimDetail(updated) : null);
    }),
  ),

  http.post(
    "*/api/v1/claims/:claimId/clarification-reply",
    gateFeature("clarification_roundtrip", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const parsed = ClarificationReplyInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid reply.",
        );
      }
      const claimId = String(params.claimId);
      const existing = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (!existing) return errorJson(404, "NOT_FOUND", "Claim not found.");

      const updated = db.claim.update({
        where: { id: { equals: claimId } },
        data: {
          status: "needs_information",
          verdict: "Clarification received",
          aiSummary: `Employee replied: ${parsed.data.message}`,
          updatedAt: new Date().toISOString(),
        },
      });
      const pendingNotes = db.notification.findMany({
        where: { claimId: { equals: claimId }, recipientId: { equals: user.id } },
      });
      for (const note of pendingNotes) {
        db.notification.update({ where: { id: { equals: note.id } }, data: { isRead: true } });
      }

      const reviewers = db.user.findMany({ where: { role: { equals: "reviewer" } } });
      for (const rev of reviewers) {
        db.notification.create({
          id: crypto.randomUUID(),
          recipientId: rev.id,
          claimId,
          claimNumber: existing.claimNumber,
          eventType: "claim.clarification_replied",
          message: `Clarification reply received on claim ${existing.claimNumber}: ${parsed.data.message.slice(0, 120)}`,
          question: existing.clarificationQuestion,
          isRead: false,
          createdAt: new Date().toISOString(),
        });
      }

      appendMockAudit({
        claimId,
        claimNumber: existing.claimNumber,
        actorId: user.id,
        actorName: user.fullName,
        actorType: "user",
        eventType: "claim.clarification_replied",
        payload: { message: parsed.data.message, documentIds: parsed.data.documentIds },
      });
      return HttpResponse.json(updated ? formatClaimDetail(updated) : null);
    }),
  ),

  http.get(
    "*/api/v1/reviews/queue",
    gateFeature("claim_list_detail", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(
          403,
          "AUTHORIZATION_ERROR",
          "Only reviewers or admins may view the queue.",
        );
      }

      const url = new URL(request.url);
      const status = url.searchParams.get("status");
      const risk = url.searchParams.get("risk");
      const search = url.searchParams.get("search")?.trim().toLowerCase();
      const limit = Number(url.searchParams.get("limit") ?? "50");
      const offset = Number(
        url.searchParams.get("offset") ?? url.searchParams.get("cursor") ?? "0",
      );

      let items = db.claim.getAll().filter((c) => QUEUE_STATUSES.has(c.status));
      if (status) items = items.filter((c) => c.status === status);
      if (risk) items = items.filter((c) => c.riskLevel === risk);
      if (search) {
        items = items.filter(
          (c) =>
            (c.vendorName ?? "").toLowerCase().includes(search) ||
            c.claimNumber.toLowerCase().includes(search) ||
            String(c.totalAmount).includes(search),
        );
      }

      items.sort((a, b) => {
        const ra = RISK_ORDER[a.riskLevel ?? "low"] ?? 3;
        const rb = RISK_ORDER[b.riskLevel ?? "low"] ?? 3;
        if (ra !== rb) return ra - rb;
        return a.createdAt.localeCompare(b.createdAt);
      });

      const total = items.length;
      const sliced = items.slice(offset, offset + limit).map((c) => ({
        id: c.id,
        claimNumber: c.claimNumber,
        submitterId: c.submitterId,
        submitterName: c.submitterName,
        status: c.status,
        riskLevel: c.riskLevel,
        vendorName: c.vendorName,
        totalAmount: c.totalAmount,
        currency: c.currency,
        category: c.category,
        verdict: c.verdict ?? c.status.replaceAll("_", " "),
        createdAt: c.createdAt,
        updatedAt: c.updatedAt,
      }));

      return HttpResponse.json({
        items: sliced,
        total,
        limit,
        offset,
        nextCursor: offset + sliced.length < total ? String(offset + limit) : null,
      });
    }),
  ),

  http.post(
    "*/api/v1/reviews/claims/:claimId/decision",
    gateFeature("human_decision", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Only reviewers or admins may decide claims.");
      }

      const parsed = ReviewDecisionInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid decision.",
        );
      }

      const claimId = String(params.claimId);
      const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (!claim) return errorJson(404, "NOT_FOUND", "Claim not found.");
      if (claim.status === "approved" || claim.status === "rejected") {
        return errorJson(409, "INVALID_STATE_TRANSITION", `Claim is already ${claim.status}.`);
      }

      const statusMap: Record<string, string> = {
        approve: "approved",
        reject: "rejected",
        request_clarification: "clarification_requested",
        escalate: "escalated",
      };
      const nextStatus = statusMap[parsed.data.action] ?? claim.status;
      const prevStatus = claim.status;

      db.claim.update({
        where: { id: { equals: claimId } },
        data: {
          status: nextStatus,
          clarificationQuestion:
            parsed.data.action === "request_clarification"
              ? (parsed.data.notes ?? "Clarification requested.")
              : claim.clarificationQuestion,
          updatedAt: new Date().toISOString(),
        },
      });

      const decision = db.decision.create({
        id: crypto.randomUUID(),
        claimId,
        reviewerId: user.id,
        reviewerName: user.fullName,
        action: parsed.data.action,
        previousStatus: prevStatus,
        newStatus: nextStatus,
        notes: parsed.data.notes ?? null,
        correctedFieldsJson: null,
        createdAt: new Date().toISOString(),
      });

      appendMockAudit({
        claimId,
        claimNumber: claim.claimNumber,
        actorId: user.id,
        actorName: user.fullName,
        actorType: "user",
        eventType: "review.decision_recorded",
        payload: { action: parsed.data.action, previousStatus: prevStatus, newStatus: nextStatus },
      });

      return HttpResponse.json({
        id: decision.id,
        claimId: decision.claimId,
        reviewerId: decision.reviewerId,
        reviewerName: decision.reviewerName,
        action: decision.action,
        previousStatus: decision.previousStatus,
        newStatus: decision.newStatus,
        notes: decision.notes,
        correctedFields: null,
        createdAt: decision.createdAt,
      });
    }),
  ),

  http.get(
    "*/api/v1/reviews/claims/:claimId/decisions",
    gateFeature("human_decision", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const decisions = db.decision.findMany({
        where: { claimId: { equals: String(params.claimId) } },
      });
      return HttpResponse.json(
        decisions.map((d) => ({
          id: d.id,
          claimId: d.claimId,
          reviewerId: d.reviewerId,
          reviewerName: d.reviewerName,
          action: d.action,
          previousStatus: d.previousStatus,
          newStatus: d.newStatus,
          notes: d.notes,
          correctedFields: parseJson<Record<string, unknown> | null>(d.correctedFieldsJson, null),
          createdAt: d.createdAt,
        })),
      );
    }),
  ),

  http.post(
    "*/api/v1/reviews/batch-approve",
    gateFeature("fast_lane_batch", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Only reviewers or admins may batch approve.");
      }

      const parsed = BatchApproveInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Invalid batch.",
        );
      }

      const approvedIds: string[] = [];
      let totalAmount = 0;
      const decisions = [];
      for (const cid of parsed.data.claimIds) {
        const claim = db.claim.findFirst({ where: { id: { equals: cid } } });
        if (claim?.status !== "compliant") continue;
        db.claim.update({
          where: { id: { equals: cid } },
          data: { status: "approved", updatedAt: new Date().toISOString() },
        });
        approvedIds.push(cid);
        totalAmount += claim.totalAmount;
        const decision = db.decision.create({
          id: crypto.randomUUID(),
          claimId: cid,
          reviewerId: user.id,
          reviewerName: user.fullName,
          action: "approve",
          previousStatus: "compliant",
          newStatus: "approved",
          notes: parsed.data.notes ?? "Fast-lane batch approval.",
          correctedFieldsJson: null,
          createdAt: new Date().toISOString(),
        });
        decisions.push({
          id: decision.id,
          claimId: decision.claimId,
          reviewerId: decision.reviewerId,
          reviewerName: decision.reviewerName,
          action: decision.action,
          previousStatus: decision.previousStatus,
          newStatus: decision.newStatus,
          notes: decision.notes,
          correctedFields: null,
          createdAt: decision.createdAt,
        });
      }

      return HttpResponse.json({
        approvedIds,
        totalAmount,
        currency: "INR",
        decisions,
      });
    }),
  ),

  http.get(
    "*/api/v1/policies",
    gateFeature("policy_management", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      const url = new URL(request.url);
      const activeOnly = url.searchParams.get("active_only") === "true";
      let items = db.policy.getAll();
      if (activeOnly) items = items.filter((p) => p.isActive);
      return HttpResponse.json(items);
    }),
  ),

  http.get(
    "*/api/v1/policies/:policyId",
    gateFeature("policy_management", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      let policy = db.policy.findFirst({ where: { id: { equals: String(params.policyId) } } });
      if (!policy) return errorJson(404, "NOT_FOUND", "Policy not found.");
      const stage = pendingPolicyIngestion.get(policy.id);
      if (stage && policy.status === "ingesting") {
        if (stage === "extracting") {
          pendingPolicyIngestion.set(policy.id, "embedding");
          const next = db.policy.update({
            where: { id: { equals: policy.id } },
            data: { ingestionStage: "embedding" },
          });
          if (next) policy = next;
        } else {
          pendingPolicyIngestion.delete(policy.id);
          const completed = db.policy.update({
            where: { id: { equals: policy.id } },
            data: { status: "indexed", ingestionStage: "ready" },
          });
          if (completed) {
            policy = completed;
          }
        }
      }
      return HttpResponse.json(policy);
    }),
  ),

  http.post(
    "*/api/v1/policies",
    gateFeature("policy_management", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const { fields, filename } = await extractMultipartFields(request, "policy.pdf");
      const title = (fields.title || "Untitled Policy").trim();
      const version = (fields.version || "1.0").trim();
      const duplicate = db.policy.findFirst({
        where: { title: { equals: title }, version: { equals: version } },
      });
      if (duplicate) {
        return errorJson(
          409,
          "CONFLICT",
          duplicate.isActive
            ? `Policy '${title}' version '${version}' already exists.`
            : `Policy '${title}' version '${version}' already exists (inactive). Reactivate or delete it before re-uploading.`,
        );
      }
      const created = db.policy.create({
        id: crypto.randomUUID(),
        title,
        category: (fields.category || "general").trim().toLowerCase(),
        version,
        effectiveDate: fields.effective_date || "2026-12-01",
        isActive: true,
        status: "uploaded",
        ingestionStage: "uploaded",
        ingestionError: null,
        storageKey: `policies/${filename}`,
        filename,
        sha256Checksum: crypto.randomUUID().replaceAll("-", ""),
        uploadedBy: user.id,
        createdAt: new Date().toISOString(),
      });
      return HttpResponse.json(created, { status: 201 });
    }),
  ),

  http.post(
    "*/api/v1/policies/:policyId/ingest",
    gateFeature("policy_ingestion", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const policyId = String(params.policyId);
      const existing = db.policy.findFirst({ where: { id: { equals: policyId } } });
      if (!existing) return errorJson(404, "NOT_FOUND", "Policy not found.");

      pendingPolicyIngestion.set(policyId, "extracting");
      const updated = db.policy.update({
        where: { id: { equals: policyId } },
        data: { status: "ingesting", ingestionStage: "extracting", ingestionError: null },
      });

      let policyRules = db.rule.findMany({ where: { policyId: { equals: policyId } } });
      if (policyRules.length === 0) {
        const ruleCode = `EXTRACTED_${existing.category.toUpperCase()}_${existing.version.replaceAll(".", "_")}`;
        const newRule = db.rule.create({
          id: crypto.randomUUID(),
          policyId,
          ruleCode,
          name: `${existing.title} cap (${existing.version})`,
          category: existing.category,
          maxAmount: existing.category === "lodging" ? 6500 : 2500,
          currency: "INR",
          requiresReceiptOver: 500,
          approvalRoleRequired: "reviewer",
          effectiveDate: existing.effectiveDate,
          isVerified: false,
          isActive: true,
          conditionsJson: JSON.stringify({
            extracted_draft: true,
            source_policy: existing.version,
          }),
          createdAt: new Date().toISOString(),
        });
        policyRules = [newRule];
      }

      return HttpResponse.json({
        policyId: updated?.id ?? existing.id,
        title: updated?.title ?? existing.title,
        version: updated?.version ?? existing.version,
        status: "ingesting",
        pagesExtracted: 8,
        chunksIndexed: 24,
        extractedRules: policyRules.map((r) => ({
          ...r,
          conditionsJson: parseJson<Record<string, unknown>>(r.conditionsJson, {}),
        })),
      });
    }),
  ),

  http.post(
    "*/api/v1/policies/:policyId/deactivate",
    gateFeature("policy_management", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const updated = db.policy.update({
        where: { id: { equals: String(params.policyId) } },
        data: { isActive: false },
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Policy not found.");
      return HttpResponse.json(updated);
    }),
  ),

  http.post(
    "*/api/v1/policies/:policyId/activate",
    gateFeature("policy_management", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const updated = db.policy.update({
        where: { id: { equals: String(params.policyId) } },
        data: { isActive: true },
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Policy not found.");
      return HttpResponse.json(updated);
    }),
  ),

  http.delete(
    "*/api/v1/policies/:policyId",
    gateFeature("policy_management", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const policyId = String(params.policyId);
      const deleted = db.policy.delete({ where: { id: { equals: policyId } } });
      if (!deleted) return errorJson(404, "NOT_FOUND", "Policy not found.");
      db.rule.deleteMany({
        where: { policyId: { equals: policyId }, isVerified: { equals: false } },
      });
      return HttpResponse.json({ deleted: true, id: policyId });
    }),
  ),

  http.post(
    "*/api/v1/policies/search",
    gateFeature("policy_management", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const parsed = PolicySearchInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(422, "VALIDATION_ERROR", "Invalid search query.");
      }
      const policy = db.policy.getAll()[0];
      return HttpResponse.json({
        query: parsed.data.query,
        hits: policy
          ? [
              {
                chunkId: crypto.randomUUID(),
                policyId: policy.id,
                policyTitle: policy.title,
                version: policy.version,
                category: policy.category,
                effectiveDate: policy.effectiveDate,
                section: "3.1 Hotel Room Caps",
                pageNumber: 4,
                score: 0.92,
                content:
                  "Standard domestic hotel stays are capped at INR 6,000 per night inclusive of base tariff.",
              },
            ]
          : [],
      });
    }),
  ),

  http.get(
    "*/api/v1/rules",
    gateFeature("structured_rules", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const url = new URL(request.url);
      const policyId = url.searchParams.get("policy_id");
      const category = url.searchParams.get("category");
      const asOfDate = url.searchParams.get("as_of_date");
      const verifiedOnly =
        url.searchParams.get("verified_only") === "true" ||
        url.searchParams.get("is_verified") === "true";
      const includeInactive = url.searchParams.get("include_inactive") === "true";

      let rules = db.rule.getAll();
      if (policyId) rules = rules.filter((r) => r.policyId === policyId);
      if (category) rules = rules.filter((r) => r.category === category);
      if (!includeInactive) rules = rules.filter((r) => r.isActive);
      if (verifiedOnly) rules = rules.filter((r) => r.isVerified);
      if (asOfDate) rules = rules.filter((r) => r.effectiveDate <= asOfDate);

      return HttpResponse.json(
        rules.map((r) => ({
          ...r,
          conditionsJson: parseJson<Record<string, unknown>>(r.conditionsJson, {}),
        })),
      );
    }),
  ),

  http.post(
    "*/api/v1/rules",
    gateFeature("structured_rules", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const parsed = RuleCreateInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(422, "VALIDATION_ERROR", "Invalid rule payload.");
      }
      const created = db.rule.create({
        id: crypto.randomUUID(),
        policyId: parsed.data.policyId ?? null,
        ruleCode: parsed.data.ruleCode,
        name: parsed.data.name,
        category: parsed.data.category,
        maxAmount: parsed.data.maxAmount ?? null,
        currency: parsed.data.currency,
        requiresReceiptOver: parsed.data.requiresReceiptOver ?? null,
        approvalRoleRequired: parsed.data.approvalRoleRequired,
        effectiveDate: parsed.data.effectiveDate,
        isVerified: false,
        isActive: parsed.data.isActive,
        conditionsJson: JSON.stringify(parsed.data.conditionsJson),
        createdAt: new Date().toISOString(),
      });
      return HttpResponse.json(
        { ...created, conditionsJson: parsed.data.conditionsJson },
        { status: 201 },
      );
    }),
  ),

  http.patch(
    "*/api/v1/rules/:ruleId",
    gateFeature("structured_rules", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const parsed = RuleUpdateInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(422, "VALIDATION_ERROR", "Invalid rule update.");
      }
      const updated = db.rule.update({
        where: { id: { equals: String(params.ruleId) } },
        data: parsed.data,
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Rule not found.");
      return HttpResponse.json({
        ...updated,
        conditionsJson: parseJson<Record<string, unknown>>(updated.conditionsJson, {}),
      });
    }),
  ),

  http.delete(
    "*/api/v1/rules/:ruleId",
    gateFeature("structured_rules", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const ruleId = String(params.ruleId);
      const deleted = db.rule.delete({ where: { id: { equals: ruleId } } });
      if (!deleted) return errorJson(404, "NOT_FOUND", "Rule not found.");
      return HttpResponse.json({ deleted: true, id: ruleId });
    }),
  ),

  http.post(
    "*/api/v1/rules/:ruleId/verify",
    gateFeature("structured_rules", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const updated = db.rule.update({
        where: { id: { equals: String(params.ruleId) } },
        data: { isVerified: true },
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Rule not found.");
      return HttpResponse.json({
        ...updated,
        conditionsJson: parseJson<Record<string, unknown>>(updated.conditionsJson, {}),
      });
    }),
  ),

  http.get(
    "*/api/v1/claims/:claimId/chat",
    gateFeature("policy_chat", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const messages = db.chatMessage
        .findMany({ where: { claimId: { equals: String(params.claimId) } } })
        .map((m) => ({
          id: m.id,
          claimId: m.claimId,
          role: m.role,
          content: m.content,
          citations: parseJson<unknown[]>(m.citationsJson, []),
          createdAt: m.createdAt,
        }));
      return HttpResponse.json({ messages });
    }),
  ),

  http.post(
    "*/api/v1/claims/:claimId/chat",
    gateFeature("policy_chat", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const parsed = AskWhyInSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(
          422,
          "VALIDATION_ERROR",
          parsed.error.issues[0]?.message ?? "Question required.",
        );
      }
      const claimId = String(params.claimId);
      const claim = db.claim.findFirst({ where: { id: { equals: claimId } } });
      if (
        !claim &&
        !(mockRuntimeControls.enforceFeatureFlags && !isFeatureMocked("claim_list_detail"))
      ) {
        return errorJson(404, "NOT_FOUND", "Claim not found.");
      }

      const findings = db.finding.findMany({ where: { claimId: { equals: claimId } } });
      const policyFinding = findings.find((f) => f.agentType === "policy_rag");
      const citations = policyFinding ? parseJson<unknown[]>(policyFinding.citationsJson, []) : [];
      const qLower = parsed.data.question.toLowerCase();

      let replyText =
        claim?.aiSummary ??
        "The parallel audit agents evaluated arithmetic, duplicate fingerprints, and retrieved policy chunks.";
      if (qLower.includes("version") || qLower.includes("effective")) {
        const firstCitation = citations[0] as
          | { document?: string; version?: string; effectiveDate?: string; section?: string }
          | undefined;
        replyText = firstCitation
          ? `Active policy version ${firstCitation.version ?? "1.0"} of ${firstCitation.document ?? "expense policy"} (${firstCitation.section ?? "General"}, effective ${firstCitation.effectiveDate ?? "claim date"}) applies to this invoice date.`
          : "Only policy versions active on the invoice date are evaluated.";
      } else if (
        qLower.includes("calc") ||
        qLower.includes("number") ||
        qLower.includes("subtotal") ||
        qLower.includes("tax") ||
        qLower.includes("break")
      ) {
        replyText = claim
          ? `Stated subtotal ${claim.subtotal} + tax ${claim.taxAmount} = ${Math.round((claim.subtotal + claim.taxAmount) * 100) / 100} vs claimed total ${claim.totalAmount} ${claim.currency}.`
          : "Subtotal and tax figures are reconciled deterministically against the stated total.";
      } else if (qLower.includes("duplicate") || qLower.includes("match")) {
        const dup = findings.find((f) => f.agentType === "duplicate");
        replyText = dup?.explanation ?? "No duplicate claim matches were detected.";
      }

      db.chatMessage.create({
        id: crypto.randomUUID(),
        claimId,
        role: "user",
        content: parsed.data.question,
        citationsJson: "[]",
        createdAt: new Date().toISOString(),
      });

      const assistantMsg = db.chatMessage.create({
        id: crypto.randomUUID(),
        claimId,
        role: "assistant",
        content: replyText,
        citationsJson: JSON.stringify(citations.slice(0, 1)),
        createdAt: new Date().toISOString(),
      });

      return HttpResponse.json({
        message: {
          id: assistantMsg.id,
          claimId: assistantMsg.claimId,
          role: "assistant",
          content: assistantMsg.content,
          citations: citations.slice(0, 1),
          createdAt: assistantMsg.createdAt,
        },
      });
    }),
  ),

  http.get(
    "*/api/v1/audit/events",
    gateFeature("audit_events", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Reviewer or admin role required.");
      }

      const url = new URL(request.url);
      const claimId = url.searchParams.get("claim_id");
      const eventType = url.searchParams.get("event_type");
      const limit = Number(url.searchParams.get("limit") ?? "100");
      const offset = Number(url.searchParams.get("offset") ?? "0");

      let events = db.auditEvent.getAll().sort((a, b) => b.seq - a.seq);
      if (claimId) events = events.filter((e) => e.claimId === claimId);
      if (eventType) events = events.filter((e) => e.eventType === eventType);

      return HttpResponse.json(
        events.slice(offset, offset + limit).map((e) => ({
          id: e.id,
          claimId: e.claimId,
          claimNumber: e.claimNumber,
          actorId: e.actorId,
          actorName: e.actorName,
          actorType: e.actorType,
          eventType: e.eventType,
          payload: parseJson<Record<string, unknown>>(e.payloadJson, {}),
          hash: e.hash,
          prevHash: e.prevHash,
          createdAt: e.createdAt,
        })),
      );
    }),
  ),

  http.get(
    "*/api/v1/audit/verify",
    gateFeature("audit_chain_verify", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Reviewer or admin role required.");
      }

      const events = db.auditEvent.getAll().sort((a, b) => a.seq - b.seq);
      let expectedPrev = "00000000000000000000000000000000";
      for (const ev of events) {
        if (ev.prevHash !== expectedPrev) {
          return HttpResponse.json({
            intact: false,
            checkedCount: events.length,
            brokenEventId: ev.id,
            brokenReason: `Previous hash mismatch at event ${ev.id}.`,
          });
        }
        expectedPrev = ev.hash;
      }

      return HttpResponse.json({
        intact: true,
        checkedCount: events.length,
        brokenEventId: null,
        brokenReason: null,
      });
    }),
  ),

  http.get(
    "*/api/v1/audit/export.csv",
    gateFeature("audit_events", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Reviewer or admin role required.");
      }
      const url = new URL(request.url);
      const claimId = url.searchParams.get("claim_id");
      const eventType = url.searchParams.get("event_type");
      let events = db.auditEvent.getAll().sort((a, b) => a.seq - b.seq);
      if (claimId) events = events.filter((e) => e.claimId === claimId);
      if (eventType) events = events.filter((e) => e.eventType === eventType);

      const safeCell = (val: string) => {
        const sanitized = /^[=+\-@\t\r]/.test(val) ? `'${val}` : val;
        return `"${sanitized.replaceAll('"', '""')}"`;
      };
      const header =
        "seq,id,created_at,event_type,actor_type,actor_name,claim_number,prev_hash,hash,payload_json";
      const rows = events.map((e) =>
        [
          String(e.seq),
          safeCell(e.id),
          safeCell(e.createdAt),
          safeCell(e.eventType),
          safeCell(e.actorType),
          safeCell(e.actorName ?? ""),
          safeCell(e.claimNumber ?? ""),
          safeCell(e.prevHash),
          safeCell(e.hash),
          safeCell(e.payloadJson),
        ].join(","),
      );
      return new HttpResponse([header, ...rows].join("\n"), {
        status: 200,
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": 'attachment; filename="audit-events.csv"',
        },
      });
    }),
  ),

  http.post(
    "*/api/v1/worker/drain",
    gateFeature("failed_jobs_retry", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Reviewer or admin role required.");
      }
      const queued = db.claim.findMany({ where: { status: { equals: "submitted" } } });
      for (const c of queued) {
        evaluateAndRecordClaimAudit(c.id);
      }
      return HttpResponse.json({
        processedCount: queued.length,
        requeuedCount: 0,
        dlqCount: 0,
        skippedCount: 0,
      });
    }),
  ),

  http.post(
    "*/api/v1/worker/drain-policies",
    gateFeature("policy_ingestion", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");
      }
      const pending = db.policy.findMany({ where: { status: { equals: "uploaded" } } });
      for (const p of pending) {
        db.policy.update({ where: { id: { equals: p.id } }, data: { status: "indexed" } });
      }
      return HttpResponse.json({
        processedCount: pending.length,
        requeuedCount: 0,
        dlqCount: 0,
        skippedCount: 0,
      });
    }),
  ),

  http.get(
    "*/api/v1/readyz",
    gateFeature("failed_jobs_retry", async () => {
      return HttpResponse.json({
        status: "ready",
        checks: {
          database: true,
          storage: true,
          queue: true,
          faiss_vector_store: true,
          llm: true,
        },
        faissIndexedVectors: db.policy.count() * 12,
        llm: {
          provider: "fallback",
          reachable: true,
          cached: false,
        },
      });
    }),
  ),

  http.get(
    "*/api/v1/insights",
    gateFeature("insights_metrics", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role === "employee") {
        return errorJson(403, "AUTHORIZATION_ERROR", "Reviewer or admin role required.");
      }

      const claims = db.claim.getAll();
      const flaggedCount = claims.filter(
        (c) => c.status !== "compliant" && c.status !== "approved",
      ).length;
      const duplicatesCount = claims.filter(
        (c) => c.scenario === "exact_duplicate" || c.scenario === "fuzzy_duplicate",
      ).length;
      const latestEval = db.evalRun.getAll().sort((a, b) => b.runDate.localeCompare(a.runDate))[0];

      return HttpResponse.json({
        metrics: {
          claimsAudited: claims.length,
          flaggedRate: claims.length > 0 ? Number((flaggedCount / claims.length).toFixed(2)) : 0,
          duplicatesCaught: duplicatesCount,
          humanAgreementRate: 0.91,
          medianLatencySec: 14,
          costPerClaimInr: 0.9,
          flaggedSeries: [
            { date: "2026-11-05", flaggedRate: 0.34, totalClaims: 18 },
            { date: "2026-11-12", flaggedRate: 0.41, totalClaims: 24 },
            { date: "2026-11-19", flaggedRate: 0.29, totalClaims: 29 },
            { date: "2026-11-26", flaggedRate: 0.37, totalClaims: 35 },
            { date: "2026-12-03", flaggedRate: 0.32, totalClaims: claims.length },
          ],
        },
        latestEval: latestEval ?? {
          id: "eval-1",
          datasetName: "docket-golden-q4-2026",
          runDate: new Date().toISOString(),
          duplicatePrecision: 0.94,
          duplicateRecall: 0.91,
          routingAccuracy: 0.88,
          medianLatencySec: 14,
          costPerClaimInr: 0.9,
          status: "completed",
          progressPercent: 100,
        },
      });
    }),
  ),

  http.post(
    "*/api/v1/insights/evaluations/run",
    gateFeature("eval_runner", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const body = (await request.json().catch(() => ({}))) as { datasetName?: string };
      const created = db.evalRun.create({
        id: crypto.randomUUID(),
        datasetName: body.datasetName ?? "docket-golden-q4-2026 (120 claims)",
        runDate: new Date().toISOString(),
        duplicatePrecision: 0.95,
        duplicateRecall: 0.92,
        routingAccuracy: 0.89,
        medianLatencySec: 13.4,
        costPerClaimInr: 0.88,
        status: "completed",
        progressPercent: 100,
      });
      return HttpResponse.json(created);
    }),
  ),

  http.get(
    "*/api/v1/ops/jobs",
    gateFeature("failed_jobs_retry", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const items = db.job.getAll().sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
      return HttpResponse.json({ items });
    }),
  ),

  http.post(
    "*/api/v1/ops/jobs/:jobId/retry",
    gateFeature("failed_jobs_retry", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const jobId = String(params.jobId);
      const updated = db.job.update({
        where: { id: { equals: jobId } },
        data: {
          status: "completed",
          error: null,
          usedFallback: true,
          updatedAt: new Date().toISOString(),
        },
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Job not found.");
      db.claim.update({
        where: { id: { equals: updated.targetId } },
        data: {
          status: "compliant",
          riskLevel: "low",
          verdict: "Retried cleanly",
          updatedAt: new Date().toISOString(),
        },
      });
      return HttpResponse.json(updated);
    }),
  ),

  http.get(
    "*/api/v1/ops/failure-simulation",
    gateFeature("failure_simulation", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");
      return HttpResponse.json(mockRuntimeControls.failureSimulation);
    }),
  ),

  http.put(
    "*/api/v1/ops/failure-simulation",
    gateFeature("failure_simulation", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");
      if (user.role !== "admin")
        return errorJson(403, "AUTHORIZATION_ERROR", "Admin role required.");

      const parsed = FailureSimulationConfigSchema.safeParse(await request.json());
      if (!parsed.success) {
        return errorJson(422, "VALIDATION_ERROR", "Invalid failure simulation config.");
      }
      mockRuntimeControls.failureSimulation = parsed.data;
      return HttpResponse.json(mockRuntimeControls.failureSimulation);
    }),
  ),

  http.get(
    "*/api/v1/notifications",
    gateFeature("notifications", async ({ request }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const url = new URL(request.url);
      const unreadOnly = url.searchParams.get("unread_only") === "true";
      let items = db.notification.findMany({ where: { recipientId: { equals: user.id } } });
      if (unreadOnly) items = items.filter((n) => !n.isRead);
      items.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
      return HttpResponse.json(items);
    }),
  ),

  http.post(
    "*/api/v1/notifications/:notificationId/read",
    gateFeature("notifications", async ({ request, params }) => {
      const fault = await applyFaultMiddleware();
      if (fault) return fault;
      const user = getRequestUser(request);
      if (!user) return errorJson(401, "AUTHENTICATION_ERROR", "Authentication required.");

      const updated = db.notification.update({
        where: { id: { equals: String(params.notificationId) } },
        data: { isRead: true },
      });
      if (!updated) return errorJson(404, "NOT_FOUND", "Notification not found.");
      return HttpResponse.json(updated);
    }),
  ),
];
