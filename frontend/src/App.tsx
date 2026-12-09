import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import { Bell, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { docketApi } from "./api/client";
import { Navbar, type AppTab } from "./components/Navbar";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { AuthPage } from "./pages/AuthPage";
import { ClaimsPage } from "./pages/ClaimsPage";
import { PolicyManagementPage } from "./pages/PolicyManagementPage";
import { ReviewQueuePage } from "./pages/ReviewQueuePage";
import type { ReadinessOut } from "./types/api";

function defaultTabForRole(role: "employee" | "reviewer" | "admin"): AppTab {
  if (role === "reviewer") return "review";
  if (role === "admin") return "policies";
  return "claims";
}

const TAB_META: Record<AppTab, { title: string; subtitle: string }> = {
  claims: {
    title: "Expenses",
    subtitle: "Submit receipts, track reimbursements, and update missing details.",
  },
  review: {
    title: "Finance Review",
    subtitle: "Review flagged expenses, verify supporting receipts, and approve payouts.",
  },
  policies: {
    title: "Company Policies",
    subtitle: "Manage expense handbooks, search guidelines, and approve spending limits.",
  },
};

function DashboardShell() {
  const { user, token, loading, logout } = useAuth();
  const [selectedTab, setSelectedTab] = useState<AppTab | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [readiness, setReadiness] = useState<ReadinessOut | null>(null);

  const refreshHeader = useCallback(async () => {
    if (!token) return;
    try {
      const [notifs, ready] = await Promise.all([
        docketApi.listNotifications(token, true),
        docketApi.readiness(),
      ]);
      setUnreadCount(Array.isArray(notifs) ? notifs.length : 0);
      setReadiness(ready);
    } catch {
      // Non-blocking status check
    }
  }, [token]);

  useEffect(() => {
    if (!user) {
      setSelectedTab(null);
      return;
    }
    void refreshHeader();
  }, [user, refreshHeader]);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F6F7F9]">
        <div className="card-flat flex items-center gap-2.5 rounded-xl px-5 py-3.5 text-sm text-[#374151]">
          <ShieldCheck className="h-4 w-4 text-[#059669]" />
          <span>Loading workspace...</span>
        </div>
      </div>
    );
  }

  if (!user) {
    return <AuthPage />;
  }

  const activeTab = selectedTab ?? defaultTabForRole(user.role);
  const meta = TAB_META[activeTab];

  return (
    <div className="flex min-h-screen flex-col bg-[#F6F7F9] lg:flex-row">
      <Navbar
        user={user}
        activeTab={activeTab}
        onSelectTab={setSelectedTab}
        unreadCount={unreadCount}
        readiness={readiness}
        onLogout={logout}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-4 border-b border-[#E5E7EB] bg-[#FFFFFF]/95 px-5 py-3.5 backdrop-blur-sm lg:px-8">
          <div>
            <h1 className="text-lg font-bold text-[#111418]">{meta.title}</h1>
            <p className="mt-0.5 text-xs text-[#6B7280]">{meta.subtitle}</p>
          </div>
          <div className="flex items-center gap-2.5">
            {unreadCount > 0 && (
              <button
                type="button"
                className="btn-outline py-1.5 text-xs"
                onClick={() => setSelectedTab("claims")}
              >
                <Bell className="h-3.5 w-3.5 text-[#059669]" />
                <span>
                  {unreadCount} update{unreadCount === 1 ? "" : "s"}
                </span>
              </button>
            )}
            <span className="rounded-md border border-[#E5E7EB] bg-[#F8F9FB] px-2.5 py-1 text-xs text-[#4B5563]">
              {user.email}
            </span>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1380px] flex-1 px-5 py-6 pb-14 lg:px-8">
          <AnimatePresence mode="wait">
            <motion.div
              key={activeTab}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.16 }}
            >
              {activeTab === "claims" && (
                <ClaimsPage onNotificationsChanged={() => void refreshHeader()} />
              )}
              {activeTab === "review" && <ReviewQueuePage />}
              {activeTab === "policies" && <PolicyManagementPage />}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <AuthProvider>
        <DashboardShell />
      </AuthProvider>
    </MotionConfig>
  );
}
