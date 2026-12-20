import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DiagnosticsTab } from "@/features/log/DiagnosticsTab";
import {
  buildDebugReport,
  clearLocalDiagnosticEvents,
  recordDiagnosticEvent,
  scrubClientText,
  stripUrlQuery,
} from "@/lib/observability";

describe("Observability helpers & DiagnosticsTab", () => {
  beforeEach(() => {
    clearLocalDiagnosticEvents();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("scrubs secrets/emails and strips URL query parameters", () => {
    expect(scrubClientText("Err alice@corp.com Bearer abc123def456 sk-abcdefghijklmno")).toBe(
      "Err [EMAIL_REDACTED] Bearer [REDACTED] [REDACTED_KEY]",
    );
    expect(stripUrlQuery("https://dockethq.vercel.app/api/v1/claims?token=secret")).toBe(
      "/api/v1/claims",
    );
  });

  it("captures events, skips telemetry loop paths, and builds a debug report", () => {
    expect(
      recordDiagnosticEvent({
        source: "http",
        level: "error",
        event_type: "ui.api_5xx",
        message: "Internal error",
        path: "/api/v1/telemetry/events",
      }),
    ).toBeNull();

    recordDiagnosticEvent({
      source: "frontend",
      level: "error",
      event_type: "ui.error_boundary",
      message: "Boom rendering submit page",
      request_id: "req_test_1",
      stack: "Error: Boom\n  at SubmitPage.tsx:1",
    });

    const parsed = JSON.parse(buildDebugReport(new Error("Boom"))) as {
      recent_events: Array<{ request_id: string }>;
      error: { message: string };
    };
    expect(parsed.error.message).toBe("Boom");
    expect(parsed.recent_events[0]?.request_id).toBe("req_test_1");
  });

  it("renders browser diagnostics even when backend endpoint is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    recordDiagnosticEvent({
      source: "frontend",
      level: "error",
      event_type: "ui.error_boundary",
      message: "Chunk load crash on /claims",
      request_id: "req_local_only",
      stack: "TypeError: error loading dynamically imported module",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <DiagnosticsTab />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Chunk load crash on /claims")).toBeInTheDocument();
    expect(
      await screen.findByText(/Could not reach backend diagnostics endpoint/),
    ).toBeInTheDocument();

    await user.click(screen.getByText("Chunk load crash on /claims"));
    expect(screen.getByText(/error loading dynamically imported module/)).toBeInTheDocument();
  });
});
