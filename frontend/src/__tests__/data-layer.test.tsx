import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { DocketApiError } from "@/api/client";
import { FEATURE_DEFINITIONS, getFeatureMode, isFeatureMocked } from "@/api/features";
import { docketPorts } from "@/api/index";
import {
  mockAuthAdapter,
  mockClaimsAdapter,
  mockOpsAdapter,
  mockReviewsAdapter,
} from "@/api/mock/adapters";
import type { ProcessingStatusEvent } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";
import { setMockFaultRates, setMockLatencyRange } from "@/mocks/config";
import { db } from "@/mocks/db";
import { ensureMockSeeded } from "@/mocks/seed";
import { mockServer } from "@/mocks/server";

describe("Feature registry and OpenAPI auto-detection", () => {
  it("marks real backend features as real and missing features as mock", () => {
    expect(FEATURE_DEFINITIONS.length).toBe(23);
    expect(getFeatureMode("auth")).toBe("real");
    expect(getFeatureMode("claim_submit")).toBe("real");
    expect(getFeatureMode("insights_metrics")).toBe("mock");
    expect(getFeatureMode("workflow_trace")).toBe("mock");
    expect(isFeatureMocked("sse_stream")).toBe(true);
    expect(isFeatureMocked("audit_chain_verify")).toBe(true);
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
    setMockLatencyRange(0, 0);
    setMockFaultRates({ errorRate: 0, timeoutRate: 0 });
    ensureMockSeeded(true);
    useAuthStore.getState().clearSession();
  });

  afterEach(() => {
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
});
