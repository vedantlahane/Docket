import { setupWorker } from "msw/browser";
import { handlers } from "@/mocks/handlers";
import { ensureMockSeeded } from "@/mocks/seed";

let started = false;

export const worker = setupWorker(...handlers);

export async function startMockWorker(): Promise<void> {
  if (started) {
    return;
  }
  ensureMockSeeded();
  await worker.start({
    onUnhandledFrame: "bypass",
    serviceWorker: {
      url: "/mockServiceWorker.js",
    },
  });
  started = true;
}
