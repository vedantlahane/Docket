import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import type * as React from "react";
import { docketPorts } from "@/api";
import { isFeatureMocked } from "@/api/features";
import { useLoginMutation, useLogoutMutation } from "@/features/auth/useAuth";
import { getHomeRouteForRole, hasAnyRole, type UserRole, useAuthStore } from "@/lib/auth";
import { env, isFlagEnabled } from "@/lib/env";
import { useGlobalShortcuts } from "@/lib/hotkeys";
import { type ThemePreference, useThemeStore } from "@/lib/theme";
import { useUiStore } from "@/lib/ui-store";
import {
  Button,
  Hairline,
  Kbd,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  TextLink,
} from "@/ui";

const DEMO_ACCOUNTS: Record<UserRole, { email: string; password: string }> = {
  employee: { email: "ananya.mehta@docket.local", password: "docket123" },
  reviewer: { email: "rohan.kapoor@docket.local", password: "docket123" },
  admin: { email: "meera.iyer@docket.local", password: "docket123" },
};

export function AppShell({ children }: { children: React.ReactNode }) {
  useGlobalShortcuts();
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const user = useAuthStore((state) => state.user);
  const accessToken = useAuthStore((state) => state.accessToken);
  const storeUnreadCount = useAuthStore((state) => state.unreadInboxCount);

  const notificationsQuery = useQuery({
    queryKey: ["notifications", "unread-count", user?.id],
    enabled: Boolean(user && user.role === "employee" && accessToken),
    queryFn: () => docketPorts.notifications.list({ unreadOnly: true, limit: 50 }),
    staleTime: 15_000,
  });

  const unreadInboxCount = notificationsQuery.data?.length ?? storeUnreadCount;

  const loginMutation = useLoginMutation();
  const logoutMutation = useLogoutMutation();

  const accountMenuOpen = useUiStore((state) => state.accountMenuOpen);
  const setAccountMenuOpen = useUiStore((state) => state.setAccountMenuOpen);
  const setCommandPaletteOpen = useUiStore((state) => state.setCommandPaletteOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);

  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);

  const isWideTableRoute = pathname.startsWith("/log") || pathname.startsWith("/policies");
  const homePath = user ? getHomeRouteForRole(user.role) : "/login";
  const allowDemoSwitch =
    isFlagEnabled(env.VITE_DEMO_MODE) ||
    isFlagEnabled(env.VITE_MOCK_MODE) ||
    isFeatureMocked("auth");

  const switchDemoAccount = async (role: UserRole) => {
    const creds = DEMO_ACCOUNTS[role];
    const res = await loginMutation.mutateAsync(creds);
    setAccountMenuOpen(false);
    void navigate({ to: getHomeRouteForRole(res.user.role) });
  };

  return (
    <div className="min-h-screen bg-paper text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-ink focus:px-4 focus:py-2 focus:text-paper"
      >
        Skip to content
      </a>

      <header className="border-b border-line">
        <div className="mx-auto flex max-w-table flex-wrap items-center justify-between gap-4 px-4 py-2">
          <Link
            to={homePath}
            className="inline-flex min-h-11 items-center text-body font-semibold text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
          >
            Docket
          </Link>

          <nav aria-label="Primary" className="flex flex-wrap items-center gap-6">
            {hasAnyRole(user, ["reviewer", "admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/queue")}>
                <Link to="/queue">Queue</Link>
              </TextLink>
            ) : null}

            {user ? (
              <TextLink asChild active={pathname.startsWith("/submit")}>
                <Link to="/submit">Submit</Link>
              </TextLink>
            ) : null}

            {hasAnyRole(user, ["reviewer", "admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/insights")}>
                <Link to="/insights">Insights</Link>
              </TextLink>
            ) : null}

            {hasAnyRole(user, ["reviewer", "admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/log")}>
                <Link to="/log">Log</Link>
              </TextLink>
            ) : null}

            {hasAnyRole(user, ["admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/policies")}>
                <Link to="/policies">Policies</Link>
              </TextLink>
            ) : null}

            {hasAnyRole(user, ["employee"]) ? (
              <TextLink asChild active={pathname.startsWith("/inbox")}>
                <Link to="/inbox">
                  Inbox
                  {unreadInboxCount > 0 ? (
                    <span className="ml-1 font-mono text-meta tabular-nums">
                      ({unreadInboxCount})
                    </span>
                  ) : null}
                </Link>
              </TextLink>
            ) : null}

            {!user ? (
              <TextLink asChild active={pathname.startsWith("/login")}>
                <Link to="/login">Sign in</Link>
              </TextLink>
            ) : null}

            <button
              type="button"
              onClick={() => setAccountMenuOpen(true)}
              className="inline-flex min-h-11 cursor-pointer items-center text-body text-ink-2 underline-offset-4 hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
            >
              {user ? user.fullName : "Menu"}
            </button>
          </nav>
        </div>
      </header>

      <main
        id="main-content"
        className={
          isWideTableRoute
            ? "mx-auto max-w-table px-4 pt-24 pb-32"
            : "mx-auto max-w-column px-4 pt-24 pb-32"
        }
      >
        {children}
      </main>

      <Sheet open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>{user ? user.fullName : "Docket"}</SheetTitle>
            <SheetDescription>
              {user ? `${user.email} · ${user.role}` : "Not signed in"}
            </SheetDescription>
          </SheetHeader>

          <div className="space-y-6 pt-6">
            <div className="space-y-3">
              <p className="font-mono text-meta text-ink-2">Theme</p>
              <div className="flex flex-wrap gap-2">
                {(["system", "light", "dark"] as const satisfies readonly ThemePreference[]).map(
                  (option) => (
                    <Button
                      key={option}
                      variant={theme === option ? "primary" : "outline"}
                      onClick={() => setTheme(option)}
                    >
                      {option === "system" ? "System" : option === "light" ? "Light" : "Dark"}
                    </Button>
                  ),
                )}
              </div>
            </div>

            <Hairline />

            <div className="space-y-2">
              <button
                type="button"
                onClick={() => {
                  setAccountMenuOpen(false);
                  setCommandPaletteOpen(true);
                }}
                className="flex min-h-11 w-full cursor-pointer items-center justify-between px-2 text-body text-ink hover:bg-paper-2"
              >
                <span>Command palette</span>
                <Kbd>Ctrl+K</Kbd>
              </button>
              <button
                type="button"
                onClick={() => {
                  setAccountMenuOpen(false);
                  setShortcutsOpen(true);
                }}
                className="flex min-h-11 w-full cursor-pointer items-center justify-between px-2 text-body text-ink hover:bg-paper-2"
              >
                <span>Keyboard shortcuts</span>
                <Kbd>?</Kbd>
              </button>
            </div>

            {allowDemoSwitch ? (
              <>
                <Hairline />
                <div className="space-y-3">
                  <p className="font-mono text-meta text-ink-2">Switch demo account</p>
                  <div className="flex flex-wrap gap-2">
                    {(["employee", "reviewer", "admin"] as const).map((role) => (
                      <Button
                        key={role}
                        variant={user?.role === role ? "primary" : "outline"}
                        loading={loginMutation.isPending}
                        onClick={() => void switchDemoAccount(role)}
                      >
                        {role}
                      </Button>
                    ))}
                  </div>
                </div>
              </>
            ) : null}

            {user ? (
              <>
                <Hairline />
                <Button
                  variant="outline"
                  className="w-full"
                  loading={logoutMutation.isPending}
                  onClick={async () => {
                    await logoutMutation.mutateAsync();
                    setAccountMenuOpen(false);
                    void navigate({ to: "/login" });
                  }}
                >
                  Sign out
                </Button>
              </>
            ) : null}
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
