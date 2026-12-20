import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useRouterState } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { docketPorts } from "@/api";
import { isFeatureMocked } from "@/api/features";
import { getHomeRouteForRole, hasAnyRole, useAuthStore } from "@/lib/auth";
import { env, isFlagEnabled } from "@/lib/env";
import { useGlobalShortcuts } from "@/lib/hotkeys";
import { useOnlineStatus } from "@/lib/online";
import { useUiStore } from "@/lib/ui-store";
import { Button } from "@/ui/Button";
import { TextLink } from "@/ui/TextLink";

const LazyAccountMenuSheet = lazy(() =>
  import("@/features/shell/AccountMenuSheet").then((mod) => ({ default: mod.AccountMenuSheet })),
);

export function AppShell({ children }: { children: React.ReactNode }) {
  useGlobalShortcuts();
  const queryClient = useQueryClient();
  const isOnline = useOnlineStatus();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const user = useAuthStore((state) => state.user);
  const accessToken = useAuthStore((state) => state.accessToken);
  const storeUnreadCount = useAuthStore((state) => state.unreadInboxCount);

  const notificationsQuery = useQuery({
    queryKey: ["notifications", "unread-count", user?.id],
    enabled: Boolean(user && accessToken),
    queryFn: () => docketPorts.notifications.list({ unreadOnly: true, limit: 50 }),
    staleTime: 15_000,
  });

  const unreadInboxCount = notificationsQuery.data?.length ?? storeUnreadCount;

  const accountMenuOpen = useUiStore((state) => state.accountMenuOpen);
  const setAccountMenuOpen = useUiStore((state) => state.setAccountMenuOpen);
  const [menuActivated, setMenuActivated] = useState(false);

  useEffect(() => {
    if (accountMenuOpen) setMenuActivated(true);
  }, [accountMenuOpen]);

  const isSubmitRoute = pathname.startsWith("/submit");
  const isWideTableRoute =
    pathname.startsWith("/log") ||
    pathname.startsWith("/policies") ||
    pathname.startsWith("/org-config") ||
    pathname.endsWith("/document") ||
    pathname.endsWith("/fix-fields");
  const homePath = user ? getHomeRouteForRole(user.role) : "/login";
  const allowDemoSwitch =
    isFlagEnabled(env.VITE_DEMO_MODE) ||
    isFlagEnabled(env.VITE_MOCK_MODE) ||
    isFeatureMocked("auth");

  return (
    <div className="min-h-screen bg-paper text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-ink focus:px-4 focus:py-2 focus:text-paper"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b border-line bg-paper/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-table flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2">
          <Link
            to={homePath}
            className="inline-flex min-h-11 items-center gap-2.5 text-body font-semibold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
          >
            <span aria-hidden="true" className="inline-block size-2.5 bg-ink" />
            <span>Docket</span>
          </Link>

          <nav
            aria-label="Primary"
            className="flex flex-wrap items-center gap-x-4 gap-y-1 sm:gap-x-6"
          >
            {hasAnyRole(user, ["reviewer", "admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/queue")}>
                <Link to="/queue">Queue</Link>
              </TextLink>
            ) : null}

            {user ? (
              <TextLink asChild active={pathname.startsWith("/claims")}>
                <Link to="/claims">Claims</Link>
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

            {hasAnyRole(user, ["admin"]) ? (
              <TextLink asChild active={pathname.startsWith("/org-config")}>
                <Link to="/org-config">Org config</Link>
              </TextLink>
            ) : null}

            {user ? (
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
              className="inline-flex min-h-9 cursor-pointer items-center border border-line bg-paper-2/60 px-3 font-mono text-meta text-ink transition-colors duration-150 hover:border-ink-2 hover:bg-paper-2 focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 sm:min-h-11"
            >
              {user ? user.fullName : "Menu"}
            </button>
          </nav>
        </div>
      </header>

      {!isOnline ? (
        <div role="status" aria-live="polite" className="border-b border-line bg-paper-2">
          <div className="mx-auto flex max-w-table flex-wrap items-center justify-between gap-4 px-4 py-2 text-body text-ink">
            <span>You are offline. Showing cached data where available.</span>
            <Button
              variant="text"
              size="compact"
              onClick={() => void queryClient.refetchQueries({ type: "active" })}
            >
              Retry
            </Button>
          </div>
        </div>
      ) : null}

      <main
        id="main-content"
        className={
          isSubmitRoute
            ? "mx-auto max-w-[1160px] px-4 pt-8 pb-24 sm:px-6 sm:pt-12"
            : isWideTableRoute
              ? "mx-auto max-w-table px-4 pt-10 pb-32 sm:pt-16"
              : "mx-auto max-w-column px-4 pt-10 pb-32 sm:pt-16"
        }
      >
        {children}
      </main>

      {menuActivated || accountMenuOpen ? (
        <Suspense fallback={null}>
          <LazyAccountMenuSheet
            open={accountMenuOpen}
            onOpenChange={setAccountMenuOpen}
            allowDemoSwitch={allowDemoSwitch}
          />
        </Suspense>
      ) : null}
    </div>
  );
}
