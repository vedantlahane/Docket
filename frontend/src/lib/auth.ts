import { create } from "zustand";

export type UserRole = "employee" | "reviewer" | "admin";

export interface AuthUser {
  id: string;
  email: string;
  fullName: string;
  role: UserRole;
}

interface AuthState {
  user: AuthUser | null;
  accessToken: string | null;
  unreadInboxCount: number;
  setSession: (user: AuthUser, accessToken: string | null) => void;
  setUnreadInboxCount: (count: number) => void;
  clearSession: () => void;
}

// Auth tokens live strictly in memory (never localStorage or sessionStorage).
export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  accessToken: null,
  unreadInboxCount: 0,
  setSession: (user, accessToken) => set({ user, accessToken }),
  setUnreadInboxCount: (unreadInboxCount) => set({ unreadInboxCount }),
  clearSession: () => set({ user: null, accessToken: null, unreadInboxCount: 0 }),
}));

export function getHomeRouteForRole(role: UserRole): "/queue" | "/submit" {
  return role === "employee" ? "/submit" : "/queue";
}

export function hasAnyRole(user: AuthUser | null, allowedRoles: readonly UserRole[]): boolean {
  if (!user) {
    return false;
  }
  return allowedRoles.includes(user.role);
}
