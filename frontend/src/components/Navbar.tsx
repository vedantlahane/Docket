import { motion } from "framer-motion";
import {
  BookOpen,
  CheckSquare,
  LogOut,
  Receipt,
  ShieldCheck,
} from "lucide-react";
import type { ReadinessOut, UserOut, UserRole } from "../types/api";
import { TAB_SPRING } from "./MotionPrimitives";

export type AppTab = "claims" | "review" | "policies";

interface NavbarProps {
  user: UserOut;
  activeTab: AppTab;
  onSelectTab: (tab: AppTab) => void;
  unreadCount: number;
  readiness: ReadinessOut | null;
  onLogout: () => void;
}

const ROLE_LABEL: Record<UserRole, string> = {
  employee: "Employee",
  reviewer: "Finance Reviewer",
  admin: "Policy Admin",
};

function getInitials(name?: string | null): string {
  const cleaned = (name || "").trim();
  if (!cleaned) return "EG";
  const parts = cleaned.split(/\s+/);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function Navbar({
  user,
  activeTab,
  onSelectTab,
  unreadCount,
  readiness,
  onLogout,
}: NavbarProps) {
  const canReview = user.role === "reviewer" || user.role === "admin";
  const isAdmin = user.role === "admin";

  const navItems: Array<{
    id: AppTab;
    label: string;
    visible: boolean;
    icon: typeof Receipt;
    badge?: number;
  }> = [
    {
      id: "claims",
      label: "Expenses",
      visible: true,
      icon: Receipt,
      badge: unreadCount > 0 ? unreadCount : undefined,
    },
    {
      id: "review",
      label: "Finance Review",
      visible: canReview,
      icon: CheckSquare,
    },
    {
      id: "policies",
      label: "Company Policies",
      visible: isAdmin,
      icon: BookOpen,
    },
  ];

  return (
    <aside className="flex w-full flex-col border-b border-[#E5E7EB] bg-[#FFFFFF] p-4 lg:sticky lg:top-0 lg:h-screen lg:w-[256px] lg:shrink-0 lg:border-r lg:border-b-0">
      <div className="mb-5 flex items-center gap-2.5 border-b border-[#E5E7EB] pb-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#111418] text-[#FFFFFF]">
          <ShieldCheck className="h-5 w-5 text-[#34D399]" />
        </div>
        <div>
          <div className="font-['Space_Grotesk'] text-base font-bold tracking-tight text-[#111418]">
            Docket
          </div>
          <div className="text-[11px] text-[#6B7280]">Expense Governance</div>
        </div>
      </div>

      <div className="mb-2 px-2.5 text-[11px] font-semibold uppercase tracking-wider text-[#9CA3AF]">
        Menu
      </div>

      <nav className="flex flex-1 flex-row flex-wrap gap-1 lg:flex-col" aria-label="Primary navigation">
        {navItems
          .filter((item) => item.visible)
          .map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`relative flex items-center justify-between gap-2.5 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors lg:w-full ${
                  isActive
                    ? "text-[#047857]"
                    : "text-[#4B5563] hover:bg-[#F3F4F6] hover:text-[#111418]"
                }`}
              >
                {isActive && (
                  <motion.div
                    layoutId="active-nav-pill"
                    transition={TAB_SPRING}
                    className="absolute inset-0 rounded-lg border border-[#059669]/25 bg-[#059669]/8"
                  />
                )}
                <span className="relative z-10 flex items-center gap-2.5">
                  <Icon
                    className={`h-4 w-4 ${isActive ? "text-[#059669]" : "text-[#6B7280]"}`}
                  />
                  <span>{item.label}</span>
                </span>
                {item.badge !== undefined && (
                  <span className="relative z-10 rounded-full bg-[#059669] px-1.5 py-0.5 text-[10px] font-bold text-[#FFFFFF]">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
      </nav>

      <div className="mt-4 flex flex-col gap-3 border-t border-[#E5E7EB] pt-4">
        {readiness && (
          <div className="flex items-center justify-between rounded-lg bg-[#F8F9FB] px-3 py-2 text-xs text-[#4B5563]">
            <span className="flex items-center gap-2">
              <span
                className={`h-2 w-2 rounded-full ${
                  readiness.status === "ready" ? "bg-[#059669]" : "bg-[#6B7280]"
                }`}
              />
              <span>{readiness.status === "ready" ? "Service Online" : "Connecting"}</span>
            </span>
            <span className="text-[11px] text-[#6B7280]">
              {readiness.faiss_indexed_vectors} sections
            </span>
          </div>
        )}

        <div className="flex items-center justify-between gap-2.5 rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#111418] text-xs font-bold text-[#FFFFFF]">
            {getInitials(user.full_name)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-[#111418]">
              {user.full_name}
            </div>
            <div className="text-[11px] text-[#6B7280]">{ROLE_LABEL[user.role]}</div>
          </div>
          <button
            type="button"
            onClick={onLogout}
            title="Sign out"
            aria-label="Sign out"
            className="rounded-md border border-[#E5E7EB] bg-[#FFFFFF] p-1.5 text-[#6B7280] transition-colors hover:border-[#111418]/30 hover:text-[#111418]"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
}
