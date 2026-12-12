import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { formatApiError } from "@/api/client";
import { isFeatureMocked, setRuntimeMockMode, useRuntimeMockMode } from "@/api/features";
import { type LoginIn, LoginInSchema, type RegisterIn, RegisterInSchema } from "@/api/schemas";
import {
  useBootstrapAdminMutation,
  useBootstrapStatusQuery,
  useLoginMutation,
} from "@/features/auth/useAuth";
import { getHomeRouteForRole, type UserRole } from "@/lib/auth";
import { env, isFlagEnabled } from "@/lib/env";
import { Button } from "@/ui/Button";
import { Field } from "@/ui/Field";
import { Hairline } from "@/ui/Hairline";
import { Input } from "@/ui/Input";
import { PageTitle } from "@/ui/PageTitle";

type AuthTab = "signin" | "bootstrap";

const BOOTSTRAP_TABS: readonly { id: AuthTab; label: string }[] = [
  { id: "signin", label: "Sign in" },
  { id: "bootstrap", label: "First admin" },
];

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

function AuthErrorAlert({ error }: { error: Error | null }) {
  if (!error) return null;
  const formatted = formatApiError(error);
  return (
    <div role="alert" className="space-y-1 border-l-2 border-ink pl-4">
      <p className="text-body text-ink">{formatted.message}</p>
      {formatted.requestId ? (
        <p className="font-mono text-meta text-ink-2">request_id: {formatted.requestId}</p>
      ) : null}
    </div>
  );
}

function BootstrapAdminForm({
  mutation,
  onSuccess,
}: {
  mutation: ReturnType<typeof useBootstrapAdminMutation>;
  onSuccess: (role: UserRole) => void;
}) {
  const form = useForm<RegisterIn>({
    resolver: zodResolver(RegisterInSchema),
    defaultValues: {
      fullName: "",
      email: "",
      password: "",
    },
  });

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      const res = await mutation.mutateAsync(values);
      onSuccess(res.user.role);
    } catch {
      // Displayed inline via mutation.error
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      <p className="text-body text-ink-2">
        Create the initial administrator account. Once created, this option is disabled and new
        employee credentials can only be provisioned by the administrator.
      </p>

      <Field
        id="bootstrap-full-name"
        label="Full name"
        error={form.formState.errors.fullName?.message}
        required
      >
        <Input
          id="bootstrap-full-name"
          type="text"
          autoComplete="name"
          placeholder="Meera Iyer"
          hasError={Boolean(form.formState.errors.fullName)}
          {...form.register("fullName")}
        />
      </Field>

      <Field
        id="bootstrap-email"
        label="Email"
        error={form.formState.errors.email?.message}
        required
      >
        <Input
          id="bootstrap-email"
          type="email"
          autoComplete="email"
          placeholder="admin@company.com"
          hasError={Boolean(form.formState.errors.email)}
          {...form.register("email")}
        />
      </Field>

      <Field
        id="bootstrap-password"
        label="Password"
        hint="Minimum 8 characters."
        error={form.formState.errors.password?.message}
        required
      >
        <Input
          id="bootstrap-password"
          type="password"
          autoComplete="new-password"
          placeholder="••••••••"
          hasError={Boolean(form.formState.errors.password)}
          {...form.register("password")}
        />
      </Field>

      <AuthErrorAlert error={mutation.error} />

      <Button type="submit" loading={mutation.isPending}>
        Create admin account
      </Button>
    </form>
  );
}

export function LoginPage({ redirectTo }: { redirectTo?: string }) {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<AuthTab>("signin");
  const bootstrapStatusQuery = useBootstrapStatusQuery();
  const loginMutation = useLoginMutation();
  const bootstrapAdminMutation = useBootstrapAdminMutation();
  useRuntimeMockMode();
  const authMocked = isFeatureMocked("auth");
  const allowDemo = isFlagEnabled(env.VITE_DEMO_MODE) || isFlagEnabled(env.VITE_MOCK_MODE);

  const bootstrapAvailable = bootstrapStatusQuery.data?.bootstrapAvailable === true;
  const currentTab: AuthTab = bootstrapAvailable ? activeTab : "signin";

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
    setActiveTab("signin");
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

  const resetMutations = () => {
    loginMutation.reset();
    bootstrapAdminMutation.reset();
  };

  const handleTabChange = (nextTab: AuthTab) => {
    setActiveTab(nextTab);
    resetMutations();
  };

  const enableMockDemoMode = async () => {
    setRuntimeMockMode(true);
    const { startMockWorker } = await import("@/mocks/browser");
    await startMockWorker();
    resetMutations();
    void bootstrapStatusQuery.refetch();
  };

  const signInForm = (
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

      <AuthErrorAlert error={loginMutation.error} />

      <Button type="submit" loading={loginMutation.isPending}>
        Sign in
      </Button>
    </form>
  );

  return (
    <section className="space-y-12">
      <PageTitle
        title="Sign in"
        subtitle="Docket expense-audit workbench."
        mockFeature={authMocked ? "auth" : undefined}
      />

      {bootstrapAvailable ? (
        <div>
          <div
            role="tablist"
            aria-label="Account access"
            className="inline-flex w-full items-center gap-6 border-b border-line"
          >
            {BOOTSTRAP_TABS.map((tab) => {
              const selected = currentTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  id={`auth-tab-${tab.id}`}
                  aria-selected={selected}
                  aria-controls={`auth-panel-${tab.id}`}
                  onClick={() => handleTabChange(tab.id)}
                  className={`inline-flex min-h-11 cursor-pointer items-center border-b-2 pb-2 text-body transition-colors duration-150 ease-out hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2 ${
                    selected ? "border-ink font-semibold text-ink" : "border-transparent text-ink-2"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div
            role="tabpanel"
            id={`auth-panel-${currentTab}`}
            aria-labelledby={`auth-tab-${currentTab}`}
            className="pt-6"
          >
            {currentTab === "signin" ? (
              signInForm
            ) : (
              <BootstrapAdminForm
                mutation={bootstrapAdminMutation}
                onSuccess={navigateAfterLogin}
              />
            )}
          </div>
        </div>
      ) : (
        signInForm
      )}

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
