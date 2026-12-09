import { create } from "zustand";

export type ThemePreference = "system" | "light" | "dark";

const THEME_STORAGE_KEY = "docket.theme";

function readInitialTheme(): ThemePreference {
  if (typeof window === "undefined") {
    return "system";
  }
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") {
      return stored;
    }
  } catch {
    return "system";
  }
  return "system";
}

function applyThemeToDocument(theme: ThemePreference): void {
  if (typeof document === "undefined") {
    return;
  }
  document.documentElement.setAttribute("data-theme", theme);
}

interface ThemeState {
  theme: ThemePreference;
  setTheme: (theme: ThemePreference) => void;
  cycleTheme: () => void;
}

const initialTheme = readInitialTheme();
applyThemeToDocument(initialTheme);

export const useThemeStore = create<ThemeState>((set, get) => ({
  theme: initialTheme,
  setTheme: (theme) => {
    applyThemeToDocument(theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage errors in restricted contexts
    }
    set({ theme });
  },
  cycleTheme: () => {
    const order: ThemePreference[] = ["system", "light", "dark"];
    const current = get().theme;
    const next = order[(order.indexOf(current) + 1) % order.length] ?? "system";
    get().setTheme(next);
  },
}));
