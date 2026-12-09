import { create } from "zustand";

interface UiState {
  commandPaletteOpen: boolean;
  shortcutsOpen: boolean;
  accountMenuOpen: boolean;
  setCommandPaletteOpen: (open: boolean) => void;
  setShortcutsOpen: (open: boolean) => void;
  setAccountMenuOpen: (open: boolean) => void;
}

// UI-only transient state. Never store server data here.
export const useUiStore = create<UiState>((set) => ({
  commandPaletteOpen: false,
  shortcutsOpen: false,
  accountMenuOpen: false,
  setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),
  setShortcutsOpen: (shortcutsOpen) => set({ shortcutsOpen }),
  setAccountMenuOpen: (accountMenuOpen) => set({ accountMenuOpen }),
}));
