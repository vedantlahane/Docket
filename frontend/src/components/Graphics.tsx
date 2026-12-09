import { motion } from "framer-motion";
import { Check, FileCheck2 } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ClaimStatus, ClaimSummaryOut } from "../types/api";

/**
 * Product-focused receipt verification preview on the Auth page.
 * Zero technical jargon; showcases the real user experience in flat Charcoal + White + Emerald.
 */
export function AuthReceiptPreviewGraphic() {
  const checks = [
    { label: "Receipt totals verified", detail: "$200.00 subtotal + $20.00 tax" },
    { label: "No duplicate expense found", detail: "Invoice #MAR-1001" },
    { label: "Travel Policy matched", detail: "Within $250/night lodging cap (§3.1)" },
  ];

  return (
    <div className="rounded-xl border border-[#FFFFFF]/12 bg-[#181B20] p-5">
      <div className="mb-4 flex items-center justify-between border-b border-[#FFFFFF]/10 pb-3.5">
        <div>
          <div className="text-xs font-medium text-[#9CA3AF]">Expense Preview</div>
          <div className="mt-0.5 font-['Space_Grotesk'] text-base font-semibold text-[#FFFFFF]">
            Marriott Downtown
          </div>
        </div>
        <div className="text-right">
          <div className="num mono text-base font-bold text-[#FFFFFF]">$220.00</div>
          <span className="inline-block rounded bg-[#059669]/20 px-2 py-0.5 text-[11px] font-semibold text-[#34D399]">
            Ready to Approve
          </span>
        </div>
      </div>

      <div className="flex flex-col gap-2.5">
        {checks.map((item, idx) => (
          <motion.div
            key={item.label}
            initial={{ opacity: 0, x: -6 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: 0.15 + idx * 0.12, duration: 0.25 }}
            className="flex items-center justify-between rounded-lg border border-[#FFFFFF]/8 bg-[#111418] px-3.5 py-2.5"
          >
            <div className="flex items-center gap-2.5">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#059669] text-[#FFFFFF]">
                <Check className="h-3 w-3" strokeWidth={2.5} />
              </span>
              <span className="text-xs font-medium text-[#F3F4F6]">{item.label}</span>
            </div>
            <span className="text-[11px] text-[#9CA3AF]">{item.detail}</span>
          </motion.div>
        ))}
      </div>
    </div>
  );
}

/**
 * Clean 4-step business progress tracker for expense claims.
 */
export function ClaimProgressStepper({
  status,
  passedReceiptCheck,
}: {
  status: ClaimStatus;
  passedReceiptCheck: boolean | null;
}) {
  const isChecked = !["submitted", "processing", "needs_manual_correction"].includes(
    status
  );
  const isFinal = status === "approved" || status === "rejected";

  const steps = [
    { label: "Submitted", done: true, active: status === "submitted" },
    {
      label: "Receipt Check",
      done: passedReceiptCheck === true || isChecked,
      attention: status === "needs_manual_correction",
    },
    { label: "Policy Check", done: isChecked },
    { label: "Final Decision", done: isFinal },
  ];

  return (
    <div className="rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3.5">
      <div className="mb-2.5 flex items-center justify-between text-xs">
        <span className="font-semibold text-[#111418]">Review Progress</span>
        <span className="text-[#6B7280]">
          {status === "needs_manual_correction"
            ? "Needs updated receipt details"
            : isFinal
              ? status === "approved"
                ? "Approved"
                : "Declined"
              : isChecked
                ? "Ready for finance review"
                : "Pending check"}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {steps.map((step, idx) => (
          <div
            key={step.label}
            className={`rounded-lg border px-3 py-2 text-xs ${
              step.attention
                ? "border-[#111418] bg-[#FFFFFF] text-[#111418]"
                : step.done
                  ? "border-[#059669]/30 bg-[#059669]/8 text-[#047857]"
                  : "border-[#E5E7EB] bg-[#FFFFFF] text-[#6B7280]"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="mono text-[10px] font-semibold">0{idx + 1}</span>
              <span
                className={`h-2 w-2 rounded-full ${
                  step.attention
                    ? "bg-[#111418]"
                    : step.done
                      ? "bg-[#059669]"
                      : "bg-[#D1D5DB]"
                }`}
              />
            </div>
            <div className="mt-1 font-semibold">{step.label}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Clean flat Recharts category spend bar chart in Charcoal + Emerald.
 */
export function SpendAnalyticsChart({ claims }: { claims: ClaimSummaryOut[] }) {
  const byCategory = new Map<string, { category: string; amount: number }>();
  for (const claim of claims) {
    const label = claim.category.replace(/_/g, " ");
    const cur = byCategory.get(label) ?? { category: label, amount: 0 };
    cur.amount += Number(claim.total_amount || 0);
    byCategory.set(label, cur);
  }
  const data = Array.from(byCategory.values())
    .sort((a, b) => b.amount - a.amount)
    .slice(0, 6);

  if (data.length === 0) {
    return (
      <div className="flex h-[180px] items-center justify-center rounded-lg border border-dashed border-[#D1D5DB] bg-[#F8F9FB] text-xs text-[#6B7280]">
        Submit expenses to view spending by category.
      </div>
    );
  }

  return (
    <div className="h-[190px] w-full">
      <ResponsiveContainer width="100%" height="100%" minWidth={200} minHeight={170}>
        <BarChart data={data} margin={{ top: 8, right: 8, left: -14, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" vertical={false} />
          <XAxis
            dataKey="category"
            tick={{ fill: "#6B7280", fontSize: 11 }}
            axisLine={{ stroke: "#E5E7EB" }}
            tickLine={false}
          />
          <YAxis
            tick={{ fill: "#6B7280", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
            tickFormatter={(v) => `$${v}`}
          />
          <Tooltip
            cursor={{ fill: "rgba(17, 20, 24, 0.04)" }}
            contentStyle={{
              backgroundColor: "#FFFFFF",
              border: "1px solid #E5E7EB",
              borderRadius: "8px",
              color: "#111418",
              fontSize: "12px",
              boxShadow: "0 4px 12px rgba(17, 20, 24, 0.08)",
            }}
            formatter={(val) => [`$${Number(val).toFixed(2)}`, "Total"]}
          />
          <Bar dataKey="amount" fill="#059669" radius={[4, 4, 0, 0]} maxBarSize={38} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/**
 * Minimal empty-state illustration.
 */
export function EmptyStateGraphic({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#D1D5DB] bg-[#F8F9FB] px-4 py-8 text-center">
      <div className="mb-2.5 flex h-10 w-10 items-center justify-center rounded-full border border-[#E5E7EB] bg-[#FFFFFF] text-[#6B7280]">
        <FileCheck2 className="h-5 w-5" />
      </div>
      <p className="m-0 max-w-xs text-xs text-[#6B7280]">{message}</p>
    </div>
  );
}
