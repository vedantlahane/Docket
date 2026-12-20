import createClient, { type Middleware } from "openapi-fetch";
import { z } from "zod";
import type { paths } from "@/api/generated/schema";
import { ApiErrorPayloadSchema } from "@/api/schemas/common";
import { useAuthStore } from "@/lib/auth";
import { env } from "@/lib/env";
import { generateRequestId, recordDiagnosticEvent } from "@/lib/observability";

export class DocketApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    options: {
      status: number;
      code?: string;
      requestId?: string;
      details?: Record<string, unknown>;
    },
  ) {
    super(message);
    this.name = "DocketApiError";
    this.status = options.status;
    this.code = options.code ?? "API_ERROR";
    this.requestId = options.requestId;
    this.details = options.details;
  }
}

function getApiBaseUrl(): string {
  const configured = env.VITE_API_URL.replace(/\/+$/, "");
  const root = configured.endsWith("/api/v1") ? configured.slice(0, -"/api/v1".length) : configured;
  if (!root && typeof window !== "undefined" && window.location?.origin?.startsWith("http")) {
    return window.location.origin;
  }
  return root;
}

export function resolveApiUrl(path: string): string {
  const base = env.VITE_API_URL.replace(/\/+$/, "");
  if (path.startsWith("/api/v1")) {
    const root = getApiBaseUrl();
    return `${root}${path}`;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${base}${normalized}`;
}

export async function parseErrorResponse(response: Response): Promise<DocketApiError> {
  const headerRequestId = response.headers.get("X-Request-ID") ?? undefined;
  let raw: unknown = null;
  try {
    raw = await response.json();
  } catch {
    return new DocketApiError(response.statusText || "Request failed.", {
      status: response.status,
      requestId: headerRequestId,
    });
  }

  const parsed = ApiErrorPayloadSchema.safeParse(raw);
  if (parsed.success) {
    if (parsed.data.error) {
      return new DocketApiError(parsed.data.error.message, {
        status: response.status,
        code: parsed.data.error.code,
        requestId: parsed.data.error.request_id ?? headerRequestId,
        details: parsed.data.error.details,
      });
    }
    if (typeof parsed.data.detail === "string") {
      return new DocketApiError(parsed.data.detail, {
        status: response.status,
        code: "VALIDATION_ERROR",
        requestId: headerRequestId,
      });
    }
    if (Array.isArray(parsed.data.detail) && parsed.data.detail.length > 0) {
      const firstMsg = parsed.data.detail[0]?.msg;
      return new DocketApiError(typeof firstMsg === "string" ? firstMsg : "Validation failed.", {
        status: response.status,
        code: "VALIDATION_ERROR",
        requestId: headerRequestId,
      });
    }
  }

  return new DocketApiError(response.statusText || "Request failed.", {
    status: response.status,
    requestId: headerRequestId,
  });
}

export function formatApiError(
  error: unknown,
  fallback = "Request failed.",
): { message: string; requestId?: string } {
  if (error instanceof DocketApiError) {
    return { message: error.message, requestId: error.requestId };
  }
  if (error instanceof z.ZodError) {
    return {
      message: "Received an unexpected response format from the server.",
    };
  }
  if (error instanceof TypeError) {
    return {
      message: "Could not reach the API server.",
    };
  }
  if (error instanceof Error) {
    if (/failed to fetch|networkerror|load failed/i.test(error.message)) {
      return { message: "Could not reach the API server." };
    }
    return { message: error.message || fallback };
  }
  return { message: fallback };
}

const authMiddleware: Middleware = {
  async onRequest({ request }) {
    const token = useAuthStore.getState().accessToken;
    if (token) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    if (!request.headers.has("X-Request-ID")) {
      request.headers.set("X-Request-ID", generateRequestId());
    }
    return request;
  },
  async onResponse({ request, response }) {
    if (!response.ok) {
      recordDiagnosticEvent({
        source: "http",
        level: response.status >= 500 ? "error" : "warn",
        event_type: response.status >= 500 ? "ui.api_5xx" : "ui.api_4xx",
        message: `${request.method} ${request.url} failed with HTTP ${response.status}`,
        request_id: response.headers.get("X-Request-ID") ?? request.headers.get("X-Request-ID"),
        method: request.method,
        path: request.url,
        status_code: response.status,
      });
    }
    return response;
  },
};

export const apiClient = createClient<paths>({
  baseUrl: getApiBaseUrl(),
  fetch: (input: RequestInfo | URL, init?: RequestInit) => globalThis.fetch(input, init),
});

apiClient.use(authMiddleware);

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = useAuthStore.getState().accessToken;
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const clientRequestId = headers.get("X-Request-ID") ?? generateRequestId();
  headers.set("X-Request-ID", clientRequestId);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const method = (init.method ?? "GET").toUpperCase();
  const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now();
  let response: Response;
  try {
    response = await fetch(resolveApiUrl(path), {
      ...init,
      headers,
    });
  } catch (err) {
    const durationMs =
      (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;
    recordDiagnosticEvent({
      source: "http",
      level: "error",
      event_type: "ui.network_error",
      message: `${method} ${path} failed: ${err instanceof Error ? err.message : "Network error"}`,
      request_id: clientRequestId,
      method,
      path,
      duration_ms: durationMs,
    });
    throw err;
  }

  const durationMs =
    (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;
  const effectiveRequestId = response.headers.get("X-Request-ID") ?? clientRequestId;

  if (!response.ok) {
    const apiErr = await parseErrorResponse(response);
    recordDiagnosticEvent({
      source: "http",
      level: response.status >= 500 ? "error" : "warn",
      event_type: response.status >= 500 ? "ui.api_5xx" : "ui.api_4xx",
      message: `${method} ${path} → HTTP ${response.status}: ${apiErr.message}`,
      request_id: apiErr.requestId ?? effectiveRequestId,
      method,
      path,
      status_code: response.status,
      duration_ms: durationMs,
      error_code: apiErr.code,
    });
    throw apiErr;
  }

  if (durationMs >= 2000) {
    recordDiagnosticEvent({
      source: "http",
      level: "warn",
      event_type: "ui.slow_request",
      message: `Slow request: ${method} ${path} took ${Math.round(durationMs)} ms`,
      request_id: effectiveRequestId,
      method,
      path,
      status_code: response.status,
      duration_ms: durationMs,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function uploadWithProgress<T>(
  path: string,
  formData: FormData,
  onProgress?: (percent: number) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", resolveApiUrl(path));
    const token = useAuthStore.getState().accessToken;
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100);
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          reject(new DocketApiError("Invalid server response.", { status: xhr.status }));
        }
        return;
      }

      try {
        const body = JSON.parse(xhr.responseText) as unknown;
        const parsed = ApiErrorPayloadSchema.safeParse(body);
        const msg =
          parsed.success && parsed.data.error ? parsed.data.error.message : "Upload failed.";
        reject(new DocketApiError(msg, { status: xhr.status }));
      } catch {
        reject(new DocketApiError("Upload failed.", { status: xhr.status }));
      }
    };

    xhr.onerror = () => {
      reject(new DocketApiError("Network error while uploading file.", { status: 0 }));
    };

    xhr.send(formData);
  });
}
