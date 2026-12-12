import { useQuery } from "@tanstack/react-query";
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { useMemo } from "react";
import { docketPorts } from "@/api";
import { useLogoutMutation } from "@/features/auth/useAuth";
import { hasAnyRole, type UserRole, useAuthStore } from "@/lib/auth";
import { formatAmount } from "@/lib/format";
import { type ThemePreference, useThemeStore } from "@/lib/theme";
import { useUiStore } from "@/lib/ui-store";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  Kbd,
} from "@/ui";

interface NavDestination {
  label: string;
  to: "/queue" | "/claims" | "/submit" | "/insights" | "/log" | "/policies" | "/inbox";
  shortcut?: string;
  roles: readonly UserRole[];
}

const NAV_DESTINATIONS: readonly NavDestination[] = [
  { label: "Queue", to: "/queue", shortcut: "G Q", roles: ["reviewer", "admin"] },
  { label: "Claims", to: "/claims", shortcut: "G C", roles: ["employee", "reviewer", "admin"] },
  { label: "Submit", to: "/submit", shortcut: "G S", roles: ["employee", "reviewer", "admin"] },
  { label: "Insights", to: "/insights", shortcut: "G I", roles: ["reviewer", "admin"] },
  { label: "Log", to: "/log", shortcut: "G L", roles: ["reviewer", "admin"] },
  { label: "Policies", to: "/policies", shortcut: "G P", roles: ["admin"] },
  { label: "Inbox", to: "/inbox", shortcut: "G B", roles: ["employee", "reviewer", "admin"] },
];

export function CommandPalette() {
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const claimMatch = /^\/claims\/([^/]+)/.exec(pathname);
  const activeClaimId = claimMatch?.[1];
  const open = useUiStore((state) => state.commandPaletteOpen);
  const setOpen = useUiStore((state) => state.setCommandPaletteOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);
  const user = useAuthStore((state) => state.user);
  const accessToken = useAuthStore((state) => state.accessToken);
  const logoutMutation = useLogoutMutation();
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);

  const claimsQuery = useQuery({
    queryKey: ["palette", "claims", user?.id],
    enabled: Boolean(open && user && accessToken),
    queryFn: () => docketPorts.claims.list({ limit: 40, offset: 0 }),
    staleTime: 30_000,
  });

  const visibleDestinations = useMemo(
    () => NAV_DESTINATIONS.filter((item) => hasAnyRole(user, item.roles)),
    [user],
  );

  const runAndClose = (action: () => void) => {
    setOpen(false);
    action();
  };

  const applyTheme = (next: ThemePreference) => {
    runAndClose(() => setTheme(next));
  };

  const claims = claimsQuery.data?.items ?? [];

  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      <CommandInput placeholder="Jump to a page, claim, or action..." />
      <CommandList>
        <CommandEmpty>No matching pages, claims, or actions.</CommandEmpty>
        {visibleDestinations.length > 0 ? (
          <CommandGroup heading="Pages">
            {visibleDestinations.map((dest) => (
              <CommandItem
                key={dest.to}
                value={`${dest.label} ${dest.to}`}
                onSelect={() => runAndClose(() => void navigate({ to: dest.to }))}
              >
                <span>{dest.label}</span>
                {dest.shortcut ? <Kbd>{dest.shortcut}</Kbd> : null}
              </CommandItem>
            ))}
          </CommandGroup>
        ) : (
          <CommandGroup heading="Account">
            <CommandItem
              value="Sign in /login"
              onSelect={() => runAndClose(() => void navigate({ to: "/login" }))}
            >
              <span>Sign in</span>
            </CommandItem>
          </CommandGroup>
        )}

        {activeClaimId && user ? (
          <>
            <CommandSeparator />
            <CommandGroup heading="Current claim">
              <CommandItem
                value="Claim overview"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Overview</span>
              </CommandItem>
              <CommandItem
                value="Claim evidence"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId/evidence",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Evidence</span>
              </CommandItem>
              <CommandItem
                value="Claim document"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId/document",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Document</span>
              </CommandItem>
              <CommandItem
                value="Fix extracted fields"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId/fix-fields",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Fix fields</span>
              </CommandItem>
              <CommandItem
                value="Workflow trace"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId/trace",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Trace</span>
              </CommandItem>
              <CommandItem
                value="Ask why explanation"
                onSelect={() =>
                  runAndClose(
                    () =>
                      void navigate({
                        to: "/claims/$claimId/ask",
                        params: { claimId: activeClaimId },
                      }),
                  )
                }
              >
                <span>Ask why</span>
              </CommandItem>
            </CommandGroup>
          </>
        ) : null}

        {claims.length > 0 ? (
          <>
            <CommandSeparator />
            <CommandGroup heading="Claims">
              {claims.map((claim) => (
                <CommandItem
                  key={claim.id}
                  value={`${claim.vendorName ?? "Unknown"} ${claim.claimNumber} ${claim.totalAmount}`}
                  onSelect={() =>
                    runAndClose(
                      () =>
                        void navigate({
                          to: "/claims/$claimId",
                          params: { claimId: claim.id },
                        }),
                    )
                  }
                >
                  <span className="truncate">
                    {claim.vendorName ?? "Unknown vendor"}{" "}
                    <span className="font-mono text-meta text-ink-2">{claim.claimNumber}</span>
                  </span>
                  <span className="font-mono text-meta tabular-nums text-ink-2">
                    {formatAmount(claim.totalAmount, claim.currency)}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </>
        ) : null}

        <CommandSeparator />

        <CommandGroup heading="Actions">
          <CommandItem
            value="Keyboard shortcuts"
            onSelect={() => runAndClose(() => setShortcutsOpen(true))}
          >
            <span>Keyboard shortcuts</span>
            <Kbd>?</Kbd>
          </CommandItem>
          <CommandItem value="Theme light paper" onSelect={() => applyTheme("light")}>
            <span>Use light paper {theme === "light" ? "(active)" : ""}</span>
          </CommandItem>
          <CommandItem value="Theme dark paper" onSelect={() => applyTheme("dark")}>
            <span>Use dark paper {theme === "dark" ? "(active)" : ""}</span>
          </CommandItem>
          <CommandItem value="Theme system" onSelect={() => applyTheme("system")}>
            <span>Use system theme {theme === "system" ? "(active)" : ""}</span>
          </CommandItem>
          {user ? (
            <CommandItem
              value="Sign out"
              onSelect={() =>
                runAndClose(async () => {
                  await logoutMutation.mutateAsync();
                  void navigate({ to: "/login" });
                })
              }
            >
              <span>Sign out</span>
            </CommandItem>
          ) : null}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
