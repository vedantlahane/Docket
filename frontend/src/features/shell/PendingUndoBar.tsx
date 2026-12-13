import { usePendingUndoStore } from "@/lib/pending-undo";
import { Button } from "@/ui/Button";

export function PendingUndoBar() {
  const pending = usePendingUndoStore((state) => state.pending);
  const undo = usePendingUndoStore((state) => state.undo);
  const retryCommit = usePendingUndoStore((state) => state.retryCommit);
  const clear = usePendingUndoStore((state) => state.clear);

  if (!pending) {
    return null;
  }

  const progressPct =
    pending.phase === "counting" ? Math.max(0, Math.min(100, (pending.secondsLeft / 5) * 100)) : 0;

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed inset-x-0 bottom-0 z-40 border-t-2 border-ink bg-paper-2"
    >
      {pending.phase === "counting" ? (
        <div className="h-0.5 w-full bg-line" aria-hidden="true">
          <div
            className="h-full bg-ink transition-[width] duration-300 ease-linear"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      ) : null}
      <div className="mx-auto flex max-w-column flex-wrap items-center justify-between gap-4 px-4 py-3">
        {pending.phase === "counting" ? (
          <>
            <p className="text-body text-ink">
              {pending.label}.{" "}
              <span className="font-mono tabular-nums text-ink-2">
                Undo ({pending.secondsLeft}s)
              </span>
            </p>
            <Button variant="outline" onClick={undo}>
              Undo
            </Button>
          </>
        ) : pending.phase === "submitting" ? (
          <p className="text-body text-ink-2">Recording {pending.label.toLowerCase()}...</p>
        ) : (
          <>
            <p role="alert" className="text-body text-ink">
              {pending.errorMessage ?? "Could not record decision."}
            </p>
            <div className="flex items-center gap-2">
              <Button variant="outline" onClick={() => void retryCommit()}>
                Try again
              </Button>
              <Button variant="text" onClick={clear}>
                Dismiss
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
