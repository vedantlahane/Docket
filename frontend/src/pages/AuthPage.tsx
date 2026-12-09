import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../api/client";
import { AuthReceiptPreviewGraphic } from "../components/Graphics";
import { TAB_SPRING } from "../components/MotionPrimitives";
import { useAuth } from "../context/AuthContext";

type AuthMode = "login" | "register" | "bootstrap";

export function AuthPage() {
  const { login, registerEmployee, bootstrapAdmin } = useAuth();
  const [mode, setMode] = useState<AuthMode>("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "login") {
        await login(email, password);
      } else if (mode === "register") {
        await registerEmployee(email, fullName, password);
      } else {
        await bootstrapAdmin(email, fullName, password);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("Sign-in failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="grid min-h-screen grid-cols-1 bg-[#F6F7F9] lg:grid-cols-[1.04fr_0.96fr]">
      <section className="flex flex-col justify-between bg-[#111418] p-8 text-[#FFFFFF] lg:p-14">
        <div className="mx-auto w-full max-w-lg lg:mx-0">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#FFFFFF]/15 bg-[#FFFFFF]/8">
              <ShieldCheck className="h-5 w-5 text-[#34D399]" />
            </div>
            <span className="font-['Space_Grotesk'] text-lg font-bold tracking-tight">
              Docket
            </span>
          </div>

          <h1 className="mt-10 text-3xl font-bold leading-[1.14] text-[#FFFFFF] lg:text-[2.45rem]">
            Expense compliance without the back-and-forth.
          </h1>
          <p className="mt-3 text-sm leading-relaxed text-[#9CA3AF]">
            Submit receipts in seconds, verify totals against your company handbook automatically,
            and give finance teams clear answers before approving payouts.
          </p>

          <div className="mt-8">
            <AuthReceiptPreviewGraphic />
          </div>
        </div>

        <div className="mt-10 flex items-center justify-between border-t border-[#FFFFFF]/10 pt-5 text-xs text-[#6B7280]">
          <span>Docket Corporate Controls</span>
          <span>Employee · Finance · Admin</span>
        </div>
      </section>

      <section className="flex items-center justify-center p-6 lg:p-12">
        <div className="card-flat w-full max-w-[420px] rounded-xl p-7">
          <div className="mb-5">
            <h2 className="text-xl font-bold text-[#111418]">
              {mode === "login"
                ? "Sign in to Docket"
                : mode === "register"
                  ? "Create your account"
                  : "First-time workspace setup"}
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              {mode === "login"
                ? "Enter your work email and password to continue."
                : mode === "register"
                  ? "Sign up to submit and track your expense reimbursements."
                  : "Set up the first Policy Administrator for a new workspace."}
            </p>
          </div>

          <div
            role="tablist"
            aria-label="Authentication mode"
            className="mb-5 grid grid-cols-3 gap-1 rounded-lg border border-[#E5E7EB] bg-[#F1F3F6] p-1"
          >
            {(
              [
                { id: "login", label: "Sign In" },
                { id: "register", label: "Create Account" },
                { id: "bootstrap", label: "Initial Setup" },
              ] as const
            ).map((tab) => {
              const active = mode === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => {
                    setMode(tab.id);
                    setError(null);
                  }}
                  className={`relative rounded-md px-2 py-1.5 text-xs font-semibold transition-colors ${
                    active ? "text-[#111418]" : "text-[#6B7280] hover:text-[#111418]"
                  }`}
                >
                  {active && (
                    <motion.div
                      layoutId="auth-mode-pill"
                      transition={TAB_SPRING}
                      className="absolute inset-0 rounded-md bg-[#FFFFFF] shadow-xs"
                    />
                  )}
                  <span className="relative z-10">{tab.label}</span>
                </button>
              );
            })}
          </div>

          <AnimatePresence>
            {error && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: "auto" }}
                exit={{ opacity: 0, height: 0 }}
                className="mb-4 rounded-lg border border-[#111418]/25 bg-[#F8F9FB] px-3 py-2.5 text-xs font-medium text-[#111418]"
              >
                {error}
              </motion.div>
            )}
          </AnimatePresence>

          <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
            <AnimatePresence initial={false}>
              {mode !== "login" && (
                <motion.div
                  key="full-name-field"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  className="overflow-hidden"
                >
                  <label
                    htmlFor="auth-full-name"
                    className="mb-1 block text-xs font-semibold text-[#374151]"
                  >
                    Full Name
                  </label>
                  <input
                    id="auth-full-name"
                    type="text"
                    required
                    minLength={2}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Jane Doe"
                    className="input-clean"
                  />
                </motion.div>
              )}
            </AnimatePresence>

            <div>
              <label
                htmlFor="auth-email"
                className="mb-1 block text-xs font-semibold text-[#374151]"
              >
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
                className="input-clean"
              />
            </div>

            <div>
              <label
                htmlFor="auth-password"
                className="mb-1 block text-xs font-semibold text-[#374151]"
              >
                Password
              </label>
              <input
                id="auth-password"
                type="password"
                required
                minLength={mode === "login" ? 1 : 8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "login" ? "Enter password" : "At least 8 characters"}
                className="input-clean"
              />
            </div>

            <button type="submit" className="btn-accent mt-1 w-full py-2.5" disabled={submitting}>
              <span>
                {submitting
                  ? "Signing in..."
                  : mode === "login"
                    ? "Sign In"
                    : mode === "register"
                      ? "Create Account"
                      : "Create Admin Account"}
              </span>
              {!submitting && <ArrowRight className="h-4 w-4" />}
            </button>
          </form>
        </div>
      </section>
    </div>
  );
}
