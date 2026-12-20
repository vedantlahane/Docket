import { beforeEach, describe, expect, it, vi } from "vitest";
import { isChunkLoadError, reloadOnceForChunkError } from "@/lib/chunk-reload";

describe("chunk-reload helpers", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("detects dynamic import and chunk-load errors across browsers", () => {
    expect(
      isChunkLoadError(
        new TypeError(
          "error loading dynamically imported module: https://dockethq.vercel.app/assets/claims-DiJ5pMjO.js",
        ),
      ),
    ).toBe(true);
    expect(
      isChunkLoadError(
        new TypeError("Failed to fetch dynamically imported module: https://example.com/a.js"),
      ),
    ).toBe(true);
    expect(isChunkLoadError(new TypeError("Importing a module script failed."))).toBe(true);
    expect(isChunkLoadError(new Error("Network timeout calling /api/v1/claims"))).toBe(false);
    expect(isChunkLoadError(null)).toBe(false);
  });

  it("reloads at most once per cooldown window", () => {
    const reload = vi.fn();
    expect(reloadOnceForChunkError(reload, 1000)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);

    // Within 15s cooldown: suppress duplicate reload loop
    expect(reloadOnceForChunkError(reload, 5000)).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);

    // After cooldown expires: allow a fresh recovery reload
    expect(reloadOnceForChunkError(reload, 20_000)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
  });
});
