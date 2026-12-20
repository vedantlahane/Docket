const RELOAD_KEY = "docket:chunk-reload-at";
const RELOAD_COOLDOWN_MS = 15_000;

const CHUNK_ERROR_PATTERNS = [
  "error loading dynamically imported module",
  "failed to fetch dynamically imported module",
  "importing a module script failed",
  "loading chunk",
  "unable to preload css",
  "chunkloaderror",
];

/** Return true when an error indicates a failed dynamic import / stale deployed bundle chunk. */
export function isChunkLoadError(error: unknown): boolean {
  if (!error) return false;
  const name = error instanceof Error ? error.name : "";
  const message = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  const combined = `${name} ${message}`.toLowerCase();
  return CHUNK_ERROR_PATTERNS.some((pat) => combined.includes(pat));
}

/**
 * Reload the page once per cooldown window to recover from a stale tab after a new deploy.
 * Returns true if a reload was initiated.
 */
export function reloadOnceForChunkError(
  reload: () => void = () => window.location.reload(),
  now: number = Date.now(),
): boolean {
  try {
    const raw = window.sessionStorage.getItem(RELOAD_KEY);
    const last = raw ? Number.parseInt(raw, 10) : Number.NaN;
    if (Number.isFinite(last) && now - last < RELOAD_COOLDOWN_MS) {
      return false;
    }
    window.sessionStorage.setItem(RELOAD_KEY, String(now));
  } catch {
    // Proceed without sessionStorage guard when storage is unavailable.
  }
  reload();
  return true;
}
