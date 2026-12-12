import { useNavigate } from "@tanstack/react-router";
import { isFeatureMocked, useRuntimeMockMode } from "@/api/features";
import { useLoginMutation, useLogoutMutation } from "@/features/auth/useAuth";
import { getHomeRouteForRole, type UserRole, useAuthStore } from "@/lib/auth";
import { type ThemePreference, useThemeStore } from "@/lib/theme";
import { useUiStore } from "@/lib/ui-store";
import { Button } from "@/ui/Button";
import { Hairline } from "@/ui/Hairline";
import { Kbd } from "@/ui/Kbd";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/ui/Sheet";

const DEMO_ACCOUNTS: Record<UserRole, { email: string; password: string }> = {
  employee: { email: "ananya.mehta@docket.local", password: "docket123" },
  reviewer: { email: "rohan.kapoor@docket.local", password: "docket123" },
  admin: { email: "meera.iyer@docket.local", password: "docket123" },
};

export interface AccountMenuSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  allowDemoSwitch: boolean;
}

export function AccountMenuSheet({ open, onOpenChange, allowDemoSwitch }: AccountMenuSheetProps) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const loginMutation = useLoginMutation();
  const logoutMutation = useLogoutMutation();
  const setCommandPaletteOpen = useUiStore((state) => state.setCommandPaletteOpen);
  const setShortcutsOpen = useUiStore((state) => state.setShortcutsOpen);
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  useRuntimeMockMode();
  const authMocked = isFeatureMocked("auth");

  const switchDemoAccount = async (role: UserRole) => {
    const creds = DEMO_ACCOUNTS[role];
    const res = await loginMutation.mutateAsync(creds);
    onOpenChange(false);
    void navigate({ to: getHomeRouteForRole(res.user.role) });
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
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
            {user?.role === "admin" ? (
              <button
                type="button"
                onClick={() => {
                  onOpenChange(false);
                  void navigate({ to: "/policies", search: { createEmployee: true } });
                }}
                className="flex min-h-11 w-full cursor-pointer items-center justify-between px-2 text-body text-ink hover:bg-paper-2"
              >
                <span>Create employee</span>
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => {
                onOpenChange(false);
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
                onOpenChange(false);
                setShortcutsOpen(true);
              }}
              className="flex min-h-11 w-full cursor-pointer items-center justify-between px-2 text-body text-ink hover:bg-paper-2"
            >
              <span>Keyboard shortcuts</span>
              <Kbd>?</Kbd>
            </button>
          </div>

          {allowDemoSwitch && authMocked ? (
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
                  onOpenChange(false);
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
  );
}
