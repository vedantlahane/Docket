import { useAuthStore } from "@/lib/auth";
import { env } from "@/lib/env";

export type DiagnosticSource = "frontend" | "http" | "backend";
export type DiagnosticLevel = "error" | "warn" | "info";

export interface DiagnosticEventDto {
  id: string;
  timestamp: string;
  source: DiagnosticSource;
  level: DiagnosticLevel;
  event_type: string;
  message: string;
  request_id?: string | null;
  method?: string | null;
  path?: string | null;
  route?: string | null;
  status_code?: number | null;
  duration_ms?: number | null;
  error_code?: string | null;
  stack?: string | null;
  user_agent?: string | null;
  release?: string | null;
  tenant_id?: string | null;
  user_id?: string | null;
  context?: Record<string, unknown>;
}

const STORAGE_KEY = "docket:debug-events";
const MAX_LOCAL_EVENTS = 120;
const SKIP_PATHS = ["/telemetry/events", "/ops/diagnostics", "/metrics", "/livez", "/readyz"];

const BEARER_RE = /\bBearer\s+[A-Za-z0-9\-._~+/]+=*/gi;
const API_KEY_RE = /\b(?:sk-[A-Za-z0-9_-]{12,}|gsk_[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,})\b/g;
const EMAIL_RE = /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g;

let localEvents: DiagnosticEventDto[] = [];
let pendingFlush: DiagnosticEventDto[] = [];
let flushTimer: number | null = null;
let initialized = false;

declare global {
  interface Window {
    __DOCKET_DEBUG_LOG__?: DiagnosticEventDto[];
    __DOCKET_DEBUG_REPORT__?: () => string;
  }
}

export function generateRequestId(): string {
  try {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return `req_${crypto.randomUUID().replaceAll("-", "")}`;
    }
  } catch {
    // Fallback below.
  }
  return `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
}

export function scrubClientText(raw: string | null | undefined, maxLen = 1500): string | undefined {
  if (!raw) return undefined;
  return raw
    .replace(BEARER_RE, "Bearer [REDACTED]")
    .replace(API_KEY_RE, "[REDACTED_KEY]")
    .replace(EMAIL_RE, "[EMAIL_REDACTED]")
    .slice(0, maxLen);
}

export function stripUrlQuery(rawUrl: string | null | undefined): string | undefined {
  if (!rawUrl) return undefined;
  try {
    const parsed = new URL(
      rawUrl,
      typeof window !== "undefined" ? window.location.origin : "http://localhost",
    );
    return parsed.pathname.slice(0, 256);
  } catch {
    return rawUrl.split("?")[0]?.slice(0, 256);
  }
}

function shouldSkipPath(path?: string | null): boolean {
  if (!path) return false;
  return SKIP_PATHS.some((skip) => path.includes(skip));
}

function loadPersistedEvents(): DiagnosticEventDto[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed) ? (parsed.slice(-MAX_LOCAL_EVENTS) as DiagnosticEventDto[]) : [];
  } catch {
    return [];
  }
}

function persistEvents(): void {
  if (typeof window === "undefined") return;
  try {
    window.__DOCKET_DEBUG_LOG__ = localEvents;
    window.sessionStorage.setItem(
      STORAGE_KEY,
      JSON.stringify(localEvents.slice(-MAX_LOCAL_EVENTS)),
    );
  } catch {
    // Ignore storage quota errors.
  }
}

function resolveTelemetryUrl(): string | null {
  const base = env.VITE_API_URL.replace(/\/+$/, "");
  if (!base) {
    return typeof window !== "undefined" && window.location.origin.startsWith("http")
      ? `${window.location.origin}/api/v1/telemetry/events`
      : null;
  }
  return base.endsWith("/api/v1") ? `${base}/telemetry/events` : `${base}/api/v1/telemetry/events`;
}

async function flushTelemetryBatch(): Promise<void> {
  if (flushTimer !== null && typeof window !== "undefined") {
    window.clearTimeout(flushTimer);
    flushTimer = null;
  }
  if (pendingFlush.length === 0) return;
  const endpoint = resolveTelemetryUrl();
  if (!endpoint) {
    pendingFlush = [];
    return;
  }
  const batch = pendingFlush.slice(0, 20);
  pendingFlush = pendingFlush.slice(20);

  const token = useAuthStore.getState().accessToken;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    // Use native fetch directly so telemetry can never recurse through apiRequest.
    await globalThis.fetch(endpoint, {
      method: "POST",
      headers,
      body: JSON.stringify({
        events: batch.map((ev) => ({
          id: ev.id,
          timestamp: ev.timestamp,
          source: ev.source === "backend" ? "frontend" : ev.source,
          level: ev.level,
          event_type: ev.event_type,
          message: ev.message,
          request_id: ev.request_id ?? undefined,
          method: ev.method ?? undefined,
          path: ev.path ?? undefined,
          route: ev.route ?? undefined,
          status_code: ev.status_code ?? undefined,
          duration_ms: ev.duration_ms ?? undefined,
          error_code: ev.error_code ?? undefined,
          stack: ev.stack ?? undefined,
          release: ev.release ?? undefined,
          context: ev.context ?? {},
        })),
      }),
      keepalive: true,
    });
  } catch {
    // Never throw from telemetry transport.
  }
}

export function getLocalDiagnosticEvents(): DiagnosticEventDto[] {
  if (localEvents.length === 0 && typeof window !== "undefined") {
    localEvents = loadPersistedEvents();
  }
  return [...localEvents].reverse();
}

export function clearLocalDiagnosticEvents(): void {
  localEvents = [];
  pendingFlush = [];
  if (typeof window !== "undefined") {
    window.__DOCKET_DEBUG_LOG__ = [];
    try {
      window.sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage errors.
    }
  }
}

export function recordDiagnosticEvent(
  input: Omit<DiagnosticEventDto, "id" | "timestamp" | "route"> & {
    id?: string;
    timestamp?: string;
    route?: string | null;
    skipRemote?: boolean;
  },
): DiagnosticEventDto | null {
  const cleanPath = stripUrlQuery(input.path);
  if (shouldSkipPath(cleanPath)) return null;

  if (localEvents.length === 0 && typeof window !== "undefined") {
    localEvents = loadPersistedEvents();
  }

  const route =
    input.route ??
    (typeof window !== "undefined" ? stripUrlQuery(window.location.pathname) : undefined);

  const event: DiagnosticEventDto = {
    id: input.id ?? generateRequestId(),
    timestamp: input.timestamp ?? new Date().toISOString(),
    source: input.source,
    level: input.level,
    event_type: input.event_type.slice(0, 80),
    message: scrubClientText(input.message, 1500) ?? "Unknown error",
    request_id: input.request_id ?? null,
    method: input.method ? input.method.toUpperCase().slice(0, 12) : null,
    path: cleanPath ?? null,
    route: route ?? null,
    status_code: input.status_code ?? null,
    duration_ms:
      typeof input.duration_ms === "number" ? Math.round(input.duration_ms * 100) / 100 : null,
    error_code: input.error_code ?? null,
    stack: scrubClientText(input.stack, 4000) ?? null,
    context: input.context ?? {},
  };

  localEvents = [...localEvents, event].slice(-MAX_LOCAL_EVENTS);
  persistEvents();

  if (!input.skipRemote && typeof window !== "undefined" && import.meta.env.MODE !== "test") {
    pendingFlush.push(event);
    if (event.level === "error") {
      void flushTelemetryBatch();
    } else if (flushTimer === null) {
      flushTimer = window.setTimeout(() => {
        void flushTelemetryBatch();
      }, 2000);
    }
  }

  return event;
}

export function buildDebugReport(error?: unknown, extra?: Record<string, unknown>): string {
  const user = useAuthStore.getState().user;
  const errObj = error instanceof Error ? error : null;
  const report = {
    generated_at: new Date().toISOString(),
    route: typeof window !== "undefined" ? window.location.pathname : undefined,
    origin: typeof window !== "undefined" ? window.location.origin : undefined,
    api_url: env.VITE_API_URL || "(same-origin)",
    online: typeof navigator !== "undefined" ? navigator.onLine : undefined,
    user_agent: typeof navigator !== "undefined" ? navigator.userAgent : undefined,
    user_role: user?.role ?? "anonymous",
    vitals: typeof window !== "undefined" ? (window.__DOCKET_VITALS__ ?? {}) : {},
    error: error
      ? {
          name: errObj?.name ?? typeof error,
          message: scrubClientText(errObj ? errObj.message : String(error), 1500),
          stack: scrubClientText(errObj?.stack, 4000),
          ...extra,
        }
      : undefined,
    recent_events: getLocalDiagnosticEvents().slice(0, 25),
  };
  return JSON.stringify(report, null, 2);
}

export async function copyDebugReport(
  error?: unknown,
  extra?: Record<string, unknown>,
): Promise<boolean> {
  const text = buildDebugReport(error, extra);
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below.
  }
  return false;
}

export function initObservability(): void {
  if (initialized || typeof window === "undefined") return;
  initialized = true;
  localEvents = loadPersistedEvents();
  window.__DOCKET_DEBUG_LOG__ = localEvents;
  window.__DOCKET_DEBUG_REPORT__ = () => buildDebugReport();

  window.addEventListener("error", (event) => {
    const err = event.error instanceof Error ? event.error : undefined;
    recordDiagnosticEvent({
      source: "frontend",
      level: "error",
      event_type: "ui.window_error",
      message: err?.message || event.message || "Uncaught window error",
      stack: err?.stack,
      context: {
        filename: stripUrlQuery(event.filename),
        lineno: event.lineno,
        colno: event.colno,
      },
    });
  });

  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    const err = reason instanceof Error ? reason : undefined;
    recordDiagnosticEvent({
      source: "frontend",
      level: "error",
      event_type: "ui.unhandled_rejection",
      message:
        err?.message || (typeof reason === "string" ? reason : "Unhandled promise rejection"),
      stack: err?.stack,
    });
  });
}
