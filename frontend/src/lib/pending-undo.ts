import { create } from "zustand";
import type { ReviewDecisionIn } from "@/api/schemas";

interface PendingDecision {
  claimId: string;
  claimNumber: string;
  action: ReviewDecisionIn["action"];
  notes?: string;
  label: string;
  secondsLeft: number;
  phase: "counting" | "submitting" | "error";
  errorMessage?: string;
  commit: () => Promise<void>;
}

interface PendingUndoState {
  pending: PendingDecision | null;
  schedule: (
    item: Omit<PendingDecision, "secondsLeft" | "phase" | "errorMessage">,
    delaySeconds?: number,
  ) => void;
  undo: () => void;
  retryCommit: () => Promise<void>;
  clear: () => void;
}

let activeTimer: number | null = null;

function stopTimer() {
  if (activeTimer !== null) {
    window.clearInterval(activeTimer);
    activeTimer = null;
  }
}

async function executeCommit(
  set: (partial: Partial<PendingUndoState>) => void,
  get: () => PendingUndoState,
  commitFn: () => Promise<void>,
) {
  stopTimer();
  const current = get().pending;
  if (!current) {
    return;
  }
  set({
    pending: {
      ...current,
      secondsLeft: 0,
      phase: "submitting",
      errorMessage: undefined,
    },
  });
  try {
    await commitFn();
    set({ pending: null });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Could not record decision.";
    set({
      pending: {
        ...current,
        secondsLeft: 0,
        phase: "error",
        errorMessage: message,
      },
    });
  }
}

// Transient UI-only state for the 5-second client-side undo window.
export const usePendingUndoStore = create<PendingUndoState>((set, get) => ({
  pending: null,

  schedule: (item, delaySeconds = 5) => {
    const previous = get().pending;
    if (previous && previous.phase === "counting") {
      stopTimer();
      void previous.commit();
    }

    stopTimer();
    set({
      pending: {
        ...item,
        secondsLeft: delaySeconds,
        phase: "counting",
      },
    });

    activeTimer = window.setInterval(() => {
      const current = get().pending;
      if (current?.phase !== "counting") {
        stopTimer();
        return;
      }
      const nextSeconds = current.secondsLeft - 1;
      if (nextSeconds <= 0) {
        void executeCommit(set, get, current.commit);
      } else {
        set({
          pending: {
            ...current,
            secondsLeft: nextSeconds,
          },
        });
      }
    }, 1000);
  },

  undo: () => {
    const current = get().pending;
    if (current?.phase !== "counting") {
      return;
    }
    stopTimer();
    set({ pending: null });
  },

  retryCommit: async () => {
    const current = get().pending;
    if (!current) {
      return;
    }
    await executeCommit(set, get, current.commit);
  },

  clear: () => {
    stopTimer();
    set({ pending: null });
  },
}));
