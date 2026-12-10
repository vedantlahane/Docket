import { setupWorker } from "msw/browser";
import { setMockEnforceFeatureFlags } from "@/mocks/config";
import { handlers } from "@/mocks/handlers";
import { ensureMockSeeded } from "@/mocks/seed";

let started = false;
let worker: ReturnType<typeof setupWorker> | null = null;

export async function startMockWorker(): Promise<void> {
  if (started || typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return;
  }
  ensureMockSeeded();
  setMockEnforceFeatureFlags(true);
  worker = setupWorker(...handlers);
  await worker.start({
    onUnhandledFrame: "bypass",
    serviceWorker: {
      url: "/mockServiceWorker.js",
    },
  });
  started = true;
}
