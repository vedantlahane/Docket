import { fetchEventSource } from "@microsoft/fetch-event-source";
import { resolveApiUrl } from "@/api/client";
import { type ProcessingStatusEvent, ProcessingStatusEventSchema } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";

export interface ClaimStreamOptions {
  claimId: string;
  onEvent: (event: ProcessingStatusEvent) => void;
  onError?: (error: Error) => void;
  onFallbackPolling?: () => void;
}

export function subscribeToClaimStream({
  claimId,
  onEvent,
  onError,
  onFallbackPolling,
}: ClaimStreamOptions): () => void {
  const controller = new AbortController();
  let switchedToPolling = false;
  const token = useAuthStore.getState().accessToken;
  const headers: Record<string, string> = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  void fetchEventSource(resolveApiUrl(`/api/v1/claims/${claimId}/stream`), {
    method: "GET",
    headers,
    signal: controller.signal,
    openWhenHidden: true,
    async onopen(response) {
      if (response.ok) {
        return;
      }
      if (response.status === 404 || response.status === 405 || response.status === 501) {
        switchedToPolling = true;
        onFallbackPolling?.();
        throw new Error("SSE endpoint unavailable; switched to polling.");
      }
      throw new Error(`Stream connection failed (${response.status}).`);
    },
    onmessage(message) {
      if (!message.data) {
        return;
      }
      const parsed = ProcessingStatusEventSchema.safeParse(JSON.parse(message.data));
      if (parsed.success) {
        onEvent(parsed.data);
      }
    },
    onerror(err) {
      if (controller.signal.aborted) {
        return;
      }
      if (switchedToPolling) {
        throw err;
      }
      switchedToPolling = true;
      onFallbackPolling?.();
      if (onError) {
        onError(err instanceof Error ? err : new Error("Stream interrupted."));
      }
      // Throw to stop automatic retry loop once fallback polling is active.
      throw err;
    },
  }).catch(() => {
    // Handled via onFallbackPolling / onError
  });

  return () => {
    controller.abort();
  };
}
