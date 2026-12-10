import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { formatApiError } from "@/api/client";
import { isFeatureMocked, setRuntimeMockMode, useRuntimeMockMode } from "@/api/features";
import { type LoginIn, LoginInSchema } from "@/api/schemas";
import { useLoginMutation } from "@/features/auth/useAuth";
import { getHomeRouteForRole, type UserRole } from "@/lib/auth";
import { env, isFlagEnabled } from "@/lib/env";
import { Button } from "@/ui/Button";
import { Field } from "@/ui/Field";
import { Hairline } from "@/ui/Hairline";
import { Input } from "@/ui/Input";
import { PageTitle } from "@/ui/PageTitle";

const DEMO_CREDENTIALS: Record<UserRole, { email: string; password: string; label: string }> = {
  employee: {
    email: "ananya.mehta@docket.local",
    password: "docket123",
    label: "Sign in as employee",
  },
  reviewer: {
    email: "rohan.kapoor@docket.local",
    password: "docket123",
    label: "Sign in as reviewer",
  },
  admin: {
    email: "meera.iyer@docket.local",
    password: "docket123",
    label: "Sign in as admin",
  },
};

export function LoginPage({ redirectTo }: { redirectTo?: string }) {
  const navigate = useNavigate();
  const loginMutation = useLoginMutation();
  useRuntimeMockMode();
  const authMocked = isFeatureMocked("auth");
  const allowDemo = isFlagEnabled(env.VITE_DEMO_MODE) || isFlagEnabled(env.VITE_MOCK_MODE);

  const form = useForm<LoginIn>({
    resolver: zodResolver(LoginInSchema),
    defaultValues: {
      email: "",
      password: "",
    },
  });

  const navigateAfterLogin = (role: UserRole) => {
    const safeRedirect =
      redirectTo?.startsWith("/") && !redirectTo.startsWith("//") ? redirectTo : undefined;
    void navigate({ to: safeRedirect ?? getHomeRouteForRole(role) });
  };

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      const res = await loginMutation.mutateAsync(values);
      navigateAfterLogin(res.user.role);
    } catch {
      // Displayed inline via loginMutation.error
    }
  });

  const signInWithDemo = async (role: UserRole) => {
    const creds = DEMO_CREDENTIALS[role];
    form.setValue("email", creds.email);
    form.setValue("password", creds.password);
    try {
      const res = await loginMutation.mutateAsync({
        email: creds.email,
        password: creds.password,
      });
      navigateAfterLogin(res.user.role);
    } catch {
      // Displayed inline via loginMutation.error
    }
  };

  const apiError = loginMutation.error;
  const formattedError = apiError ? formatApiError(apiError) : null;
  const errorMessage = formattedError?.message ?? null;
  const requestId = formattedError?.requestId;

  const enableMockDemoMode = async () => {
    setRuntimeMockMode(true);
    const { startMockWorker } = await import("@/mocks/browser");
    await startMockWorker();
    loginMutation.reset();
  };

  return (
    <section className="space-y-12">
      <PageTitle
        title="Sign in"
        subtitle="Docket expense-audit workbench."
        mockFeature={authMocked ? "auth" : undefined}
      />

      <form onSubmit={onSubmit} noValidate className="space-y-6">
        <Field id="login-email" label="Email" error={form.formState.errors.email?.message} required>
          <Input
            id="login-email"
            type="email"
            autoComplete="email"
            placeholder="name@company.com"
            hasError={Boolean(form.formState.errors.email)}
            {...form.register("email")}
          />
        </Field>

        <Field
          id="login-password"
          label="Password"
          error={form.formState.errors.password?.message}
          required
        >
          <Input
            id="login-password"
            type="password"
            autoComplete="current-password"
            placeholder="••••••••"
            hasError={Boolean(form.formState.errors.password)}
            {...form.register("password")}
          />
        </Field>

        {errorMessage ? (
          <div role="alert" className="space-y-1 border-l-2 border-ink pl-4">
            <p className="text-body text-ink">{errorMessage}</p>
            {requestId ? (
              <p className="font-mono text-meta text-ink-2">request_id: {requestId}</p>
            ) : null}
          </div>
        ) : null}

        <Button type="submit" loading={loginMutation.isPending}>
          Sign in
        </Button>
      </form>

      {allowDemo && authMocked ? (
        <>
          <Hairline />
          <div className="space-y-4">
            <p className="text-body text-ink-2">Demo credentials</p>
            <div className="flex flex-wrap gap-4">
              {(["employee", "reviewer", "admin"] as const).map((role) => (
                <Button
                  key={role}
                  variant="outline"
                  disabled={loginMutation.isPending}
                  onClick={() => void signInWithDemo(role)}
                >
                  {DEMO_CREDENTIALS[role].label}
                </Button>
              ))}
            </div>
          </div>
        </>
      ) : allowDemo && !authMocked ? (
        <>
          <Hairline />
          <div className="flex flex-wrap items-center justify-between gap-4">
            <p className="text-body text-ink-2">Testing without the local backend?</p>
            <Button variant="text" size="compact" onClick={() => void enableMockDemoMode()}>
              Use mock demo data
            </Button>
          </div>
        </>
      ) : null}
    </section>
  );
}
