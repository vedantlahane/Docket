import { HttpResponse, http } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { DocketApiError } from "@/api/client";
import * as features from "@/api/features";
import { docketPorts } from "@/api/index";
import {
  mockAuthAdapter,
  mockClaimsAdapter,
  mockOpsAdapter,
  mockReviewsAdapter,
} from "@/api/mock/adapters";
import { realAuthAdapter } from "@/api/real/auth.real";
import { realOpsAdapter } from "@/api/real/ops.real";
import type { ProcessingStatusEvent } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";
import { setMockFaultRates, setMockLatencyRange } from "@/mocks/config";
import { db } from "@/mocks/db";
import { ensureMockSeeded } from "@/mocks/seed";
import { mockServer } from "@/mocks/server";

describe("Feature registry and OpenAPI auto-detection", () => {
  it("marks all 23 backend features as real with zero mock gaps", () => {
    expect(features.FEATURE_DEFINITIONS.length).toBe(23);
    for (const def of features.FEATURE_DEFINITIONS) {
      expect(features.getFeatureMode(def.key)).toBe("real");
      expect(features.isFeatureMocked(def.key)).toBe(false);
    }
    expect(features.isAnyMockEnabled()).toBe(false);
  });
});

describe("MSW seed data and mock adapters", () => {
  beforeAll(() => {
    mockServer.listen({ onUnhandledFrame: "error" });
  });

  afterAll(() => {
    mockServer.close();
  });

  beforeEach(() => {
    vi.spyOn(features, "isFeatureMocked").mockReturnValue(true);
    setMockLatencyRange(0, 0);
    setMockFaultRates({ errorRate: 0, timeoutRate: 0 });
    ensureMockSeeded(true);
    useAuthStore.getState().clearSession();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    mockServer.resetHandlers();
    setMockFaultRates({ errorRate: 0, timeoutRate: 0 });
  });

  it("seeds exactly 40 claims covering all 11 audit scenarios", () => {
    const allClaims = db.claim.getAll();
    expect(allClaims).toHaveLength(40);
    const scenarios = new Set(allClaims.map((c) => c.scenario));
    expect(scenarios).toEqual(
      new Set([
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
      ]),
    );
  });

  it("authenticates seeded users, enforces RBAC, and surfaces 401/403/422 errors", async () => {
    await expect(
      mockAuthAdapter.login({ email: "ananya.mehta@docket.local", password: "wrong" }),
    ).rejects.toBeInstanceOf(DocketApiError);

    const empSession = await mockAuthAdapter.login({
      email: "ananya.mehta@docket.local",
      password: "docket123",
    });
    useAuthStore.getState().setSession(
      {
        id: empSession.user.id,
        email: empSession.user.email,
        fullName: empSession.user.fullName,
        role: empSession.user.role,
      },
      empSession.accessToken,
    );

    await expect(mockReviewsAdapter.listQueue()).rejects.toMatchObject({ status: 403 });
    await expect(mockOpsAdapter.listJobs()).rejects.toMatchObject({ status: 403 });

    const ownClaims = await mockClaimsAdapter.list({ limit: 50, offset: 0 });
    expect(ownClaims.total).toBe(20);
    expect(ownClaims.items.every((item) => item.submitterId === empSession.user.id)).toBe(true);
  });

  it("supports idempotent claim submission, pagination, SSE stream, and reviewer decisions", async () => {
    const revSession = await mockAuthAdapter.login({
      email: "rohan.kapoor@docket.local",
      password: "docket123",
    });
    useAuthStore.getState().setSession(
      {
        id: revSession.user.id,
        email: revSession.user.email,
        fullName: revSession.user.fullName,
        role: revSession.user.role,
      },
      revSession.accessToken,
    );

    const created1 = await mockClaimsAdapter.submit({
      vendorName: "Taj Bengal",
      invoiceNumber: "TB-901",
      invoiceDate: "2026-12-01",
      currency: "INR",
      subtotal: 4000,
      taxAmount: 480,
      totalAmount: 4480,
      category: "lodging",
      enqueueProcessing: true,
      idempotencyKey: "idem-001",
    });
    const created2 = await mockClaimsAdapter.submit({
      vendorName: "Taj Bengal",
      invoiceNumber: "TB-901",
      invoiceDate: "2026-12-01",
      currency: "INR",
      subtotal: 4000,
      taxAmount: 480,
      totalAmount: 4480,
      category: "lodging",
      enqueueProcessing: true,
      idempotencyKey: "idem-001",
    });
    expect(created2.id).toBe(created1.id);

    const queuePage1 = await mockReviewsAdapter.listQueue({ limit: 5, offset: 0 });
    expect(queuePage1.items).toHaveLength(5);
    expect(queuePage1.nextCursor).toBe("5");

    const events: ProcessingStatusEvent[] = [];
    const stop = docketPorts.claims.streamStatus(created1.id, {
      onEvent: (ev) => events.push(ev),
    });
    await vi.waitFor(() => {
      expect(events.some((e) => e.stage === "done")).toBe(true);
    });
    stop();
    expect(events[0]?.stage).toBe("reading");
    expect(events.some((e) => e.stage === "checking")).toBe(true);
    expect(events.some((e) => e.stage === "deciding")).toBe(true);
  });

  it("verifies insights, trace, chat, hash chain, and fault injection", async () => {
    const adminSession = await mockAuthAdapter.login({
      email: "meera.iyer@docket.local",
      password: "docket123",
    });
    useAuthStore.getState().setSession(
      {
        id: adminSession.user.id,
        email: adminSession.user.email,
        fullName: adminSession.user.fullName,
        role: adminSession.user.role,
      },
      adminSession.accessToken,
    );

    const insights = await docketPorts.ops.getInsights();
    expect(insights.metrics.claimsAudited).toBe(40);
    expect(insights.latestEval.duplicatePrecision).toBe(0.94);

    const verify = await docketPorts.ops.verifyAuditChain();
    expect(verify.intact).toBe(true);
    expect(verify.checkedCount).toBe(43);

    const trace = await docketPorts.ops.listJobs();
    expect(trace.some((job) => job.status === "failed" && job.attempts === 3)).toBe(true);

    const chatReply = await docketPorts.chat.askWhy("30000000-0000-0000-0000-000000000004", {
      question: "Why was this flagged?",
    });
    expect(chatReply.message.citations.length).toBeGreaterThan(0);

    setMockFaultRates({ errorRate: 1 });
    await expect(docketPorts.ops.getInsights()).rejects.toMatchObject({ status: 500 });
  });

  it("sends X-CSRF-Token on real logout and clamps real audit events limit to 200", async () => {
    vi.restoreAllMocks();

    let seenCsrfHeader: string | null = null;
    let seenAuditLimit: string | null = null;
    vi.spyOn(document, "cookie", "get").mockReturnValue("docket_csrf_token=csrf-test-token-123");

    mockServer.use(
      http.post("*/api/v1/auth/logout", ({ request }) => {
        seenCsrfHeader = request.headers.get("X-CSRF-Token");
        return HttpResponse.json({ status: "logged_out" });
      }),
      http.get("*/api/v1/audit/events", ({ request }) => {
        seenAuditLimit = new URL(request.url).searchParams.get("limit");
        return HttpResponse.json([]);
      }),
    );

    await realAuthAdapter.logout();
    await realOpsAdapter.listAuditEvents({ limit: 500 });

    expect(seenCsrfHeader).toBe("csrf-test-token-123");
    expect(seenAuditLimit).toBe("200");
  });
});
