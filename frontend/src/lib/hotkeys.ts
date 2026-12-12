import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { useHotkeys } from "react-hotkeys-hook";
import { hasAnyRole, useAuthStore } from "@/lib/auth";
import { useUiStore } from "@/lib/ui-store";

export function useGlobalShortcuts(): void {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const setCommandPaletteOpen = useUiStore((state) => state.setCommandPaletteOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);
  const gPressedAtRef = useRef<number | null>(null);

  useHotkeys(
    "mod+k",
    (event) => {
      event.preventDefault();
      setCommandPaletteOpen(true);
    },
    { enableOnFormTags: true },
    [setCommandPaletteOpen],
  );

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }

      if (event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }

      if (event.key === "?") {
        event.preventDefault();
        setShortcutsOpen(true);
        return;
      }

      const key = event.key.toLowerCase();
      const now = Date.now();

      if (key === "g") {
        gPressedAtRef.current = now;
        return;
      }

      const pressedAt = gPressedAtRef.current;
      if (pressedAt !== null && now - pressedAt <= 800 && user) {
        gPressedAtRef.current = null;
        if (key === "q" && hasAnyRole(user, ["reviewer", "admin"])) {
          event.preventDefault();
          void navigate({ to: "/queue" });
        } else if (key === "i" && hasAnyRole(user, ["reviewer", "admin"])) {
          event.preventDefault();
          void navigate({ to: "/insights" });
        } else if (key === "l" && hasAnyRole(user, ["reviewer", "admin"])) {
          event.preventDefault();
          void navigate({ to: "/log" });
        } else if (key === "c") {
          event.preventDefault();
          void navigate({ to: "/claims" });
        } else if (key === "s") {
          event.preventDefault();
          void navigate({ to: "/submit" });
        } else if (key === "b") {
          event.preventDefault();
          void navigate({ to: "/inbox" });
        } else if (key === "p" && hasAnyRole(user, ["admin"])) {
          event.preventDefault();
          void navigate({ to: "/policies" });
        }
        return;
      }

      gPressedAtRef.current = null;
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigate, setShortcutsOpen, user]);
}
