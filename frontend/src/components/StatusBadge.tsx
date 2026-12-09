import type { ClaimStatus, FindingSeverity, PolicyStatus, RiskLevel } from "../types/api";

const STATUS_LABEL: Record<ClaimStatus, string> = {
  submitted: "Submitted",
  processing: "Checking",
  needs_manual_correction: "Needs Details",
  compliant: "Ready to Approve",
  needs_information: "Info Requested",
  non_compliant: "Policy Flag",
  escalated: "Escalated",
  approved: "Approved",
  rejected: "Declined",
  clarification_requested: "Clarification Needed",
};

const STATUS_STYLE: Record<ClaimStatus, string> = {
  approved: "bg-[#059669]/10 text-[#047857] border-[#059669]/25",
  compliant: "bg-[#059669]/10 text-[#047857] border-[#059669]/25",
  submitted: "bg-[#111418]/5 text-[#374151] border-[#111418]/15",
  processing: "bg-[#059669]/8 text-[#059669] border-[#059669]/20",
  needs_manual_correction: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
  needs_information: "bg-[#111418]/8 text-[#111418] border-[#111418]/25",
  clarification_requested: "bg-[#111418]/8 text-[#111418] border-[#111418]/25",
  non_compliant: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
  escalated: "bg-[#111418] text-[#FFFFFF] border-[#059669]",
  rejected: "bg-[#F3F4F6] text-[#6B7280] border-[#D1D5DB] line-through",
};

const RISK_LABEL: Record<RiskLevel, string> = {
  low: "Low Risk",
  medium: "Medium Risk",
  high: "High Risk",
  critical: "Critical",
};

const RISK_STYLE: Record<RiskLevel, string> = {
  low: "bg-[#059669]/10 text-[#047857] border-[#059669]/25",
  medium: "bg-[#111418]/6 text-[#374151] border-[#111418]/15",
  high: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
  critical: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
};

const SEVERITY_LABEL: Record<FindingSeverity, string> = {
  info: "Passed",
  warning: "Review",
  violation: "Flagged",
  critical: "Urgent",
};

const SEVERITY_STYLE: Record<FindingSeverity, string> = {
  info: "bg-[#059669]/10 text-[#047857] border-[#059669]/25",
  warning: "bg-[#111418]/8 text-[#111418] border-[#111418]/20",
  violation: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
  critical: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
};

const POLICY_LABEL: Record<PolicyStatus, string> = {
  uploaded: "Uploaded",
  ingesting: "Processing",
  indexed: "Active",
  failed: "Error",
};

const POLICY_STYLE: Record<PolicyStatus, string> = {
  uploaded: "bg-[#111418]/6 text-[#374151] border-[#111418]/15",
  ingesting: "bg-[#059669]/10 text-[#059669] border-[#059669]/25",
  indexed: "bg-[#059669]/10 text-[#047857] border-[#059669]/25",
  failed: "bg-[#111418] text-[#FFFFFF] border-[#111418]",
};

export function ClaimStatusBadge({ status }: { status: ClaimStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${
        STATUS_STYLE[status] || STATUS_STYLE.submitted
      }`}
    >
      {STATUS_LABEL[status] || status.replace(/_/g, " ")}
    </span>
  );
}

export function RiskBadge({ risk }: { risk: RiskLevel | null }) {
  if (!risk) return <span className="text-xs text-[#9CA3AF]">—</span>;
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium ${RISK_STYLE[risk]}`}
    >
      {RISK_LABEL[risk]}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: FindingSeverity }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${SEVERITY_STYLE[severity]}`}
    >
      {SEVERITY_LABEL[severity]}
    </span>
  );
}

export function PolicyStatusBadge({ status }: { status: PolicyStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${POLICY_STYLE[status]}`}
    >
      {POLICY_LABEL[status]}
    </span>
  );
}
