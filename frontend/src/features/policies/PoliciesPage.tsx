import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { DocketApiError } from "@/api/client";
import {
  type AdminCreateUserIn,
  AdminCreateUserInSchema,
  type PolicyDoc,
  type PolicyStatus,
  type Rule,
  type UserRole,
} from "@/api/schemas";
import { useAdminCreateUserMutation } from "@/features/auth/useAuth";
import {
  formatPolicyIngestionStage,
  type PolicyUploadStage,
  useActivatePolicyMutation,
  useCreateRuleMutation,
  useDeactivatePolicyMutation,
  useDeletePolicyMutation,
  useDeleteRuleMutation,
  usePoliciesListQuery,
  usePolicyIngestionPollQuery,
  usePolicySearchMutation,
  useRetryPolicyIngestMutation,
  useRulesListQuery,
  useSaveRuleVersionMutation,
  useToggleRuleActiveMutation,
  useUploadPolicyMutation,
  useVerifyRuleMutation,
} from "@/features/policies/usePolicies";
import { CURRENCIES } from "@/features/submit/useSubmit";
import { formatAmount, formatShortDate, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Dot,
  type DotState,
  type DotTone,
  Empty,
  ErrorState,
  Field,
  Hairline,
  Input,
  MockMarker,
  PageTitle,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  useDelayedLoading,
} from "@/ui";

export interface PoliciesPageProps {
  asOfDate?: string;
  openCreateUser?: boolean;
}

const POLICY_CATEGORIES = [
  "lodging",
  "travel",
  "meals",
  "ground_transport",
  "airfare",
  "software",
  "general",
] as const;

function mapIngestionDot(
  status: PolicyStatus,
  ingestionStage?: string | null,
): {
  tone: DotTone;
  state: DotState;
  label: string;
  detail: string;
} {
  const stageInfo = formatPolicyIngestionStage(status, ingestionStage);
  switch (status) {
    case "uploaded":
      return {
        tone: "neutral",
        state: "empty",
        label: stageInfo.dotLabel,
        detail: stageInfo.detailLabel,
      };
    case "ingesting":
      return {
        tone: "medium",
        state: "pulse",
        label: stageInfo.dotLabel,
        detail: stageInfo.detailLabel,
      };
    case "indexed":
      return {
        tone: "low",
        state: "solid",
        label: stageInfo.dotLabel,
        detail: stageInfo.detailLabel,
      };
    case "failed":
      return {
        tone: "high",
        state: "solid",
        label: stageInfo.dotLabel,
        detail: stageInfo.detailLabel,
      };
  }
}

function resolveActivePolicyIdsByDate(policies: PolicyDoc[], asOfDate: string): Set<string> {
  const bestByTitle = new Map<string, PolicyDoc>();
  for (const policy of policies) {
    if (!policy.isActive || policy.effectiveDate > asOfDate) {
      continue;
    }
    const key = policy.title.toLowerCase();
    const current = bestByTitle.get(key);
    if (!current || policy.effectiveDate > current.effectiveDate) {
      bestByTitle.set(key, policy);
    }
  }
  return new Set(Array.from(bestByTitle.values()).map((item) => item.id));
}

function CreateUserDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const fullNameId = useId();
  const emailId = useId();
  const passwordId = useId();
  const roleId = useId();

  const createUserMutation = useAdminCreateUserMutation();
  const form = useForm<AdminCreateUserIn>({
    resolver: zodResolver(AdminCreateUserInSchema),
    defaultValues: {
      fullName: "",
      email: "",
      password: "",
      role: "employee",
    },
  });

  const handleOpenChange = (nextOpen: boolean) => {
    onOpenChange(nextOpen);
    if (!nextOpen) {
      form.reset({
        fullName: "",
        email: "",
        password: "",
        role: "employee",
      });
      createUserMutation.reset();
    }
  };

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      const created = await createUserMutation.mutateAsync(values);
      toast.success(`Created ${created.role} account for ${created.email}.`);
      handleOpenChange(false);
    } catch {
      // Inline ErrorState displays createUserMutation.error
    }
  });

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create user account</DialogTitle>
          <DialogDescription>
            Create login credentials for an employee, reviewer, or administrator.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          <Field
            id={fullNameId}
            label="Full name"
            error={form.formState.errors.fullName?.message}
            required
          >
            <Input
              id={fullNameId}
              type="text"
              autoComplete="name"
              placeholder="Ananya Mehta"
              hasError={Boolean(form.formState.errors.fullName)}
              {...form.register("fullName")}
            />
          </Field>

          <Field id={emailId} label="Email" error={form.formState.errors.email?.message} required>
            <Input
              id={emailId}
              type="email"
              autoComplete="off"
              placeholder="user@company.com"
              hasError={Boolean(form.formState.errors.email)}
              {...form.register("email")}
            />
          </Field>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              id={passwordId}
              label="Password"
              hint="Minimum 8 characters."
              error={form.formState.errors.password?.message}
              required
            >
              <Input
                id={passwordId}
                type="password"
                autoComplete="new-password"
                placeholder="••••••••"
                hasError={Boolean(form.formState.errors.password)}
                {...form.register("password")}
              />
            </Field>

            <Field id={roleId} label="Role" error={form.formState.errors.role?.message} required>
              <Select
                value={form.watch("role")}
                onValueChange={(value) =>
                  form.setValue("role", value as UserRole, { shouldValidate: true })
                }
              >
                <SelectTrigger id={roleId}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="employee">Employee</SelectItem>
                  <SelectItem value="reviewer">Reviewer</SelectItem>
                  <SelectItem value="admin">Admin</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          </div>

          {createUserMutation.isError ? (
            <ErrorState
              message="Could not create user account."
              cause={
                createUserMutation.error instanceof Error
                  ? createUserMutation.error.message
                  : undefined
              }
              requestId={
                createUserMutation.error instanceof DocketApiError
                  ? createUserMutation.error.requestId
                  : undefined
              }
            />
          ) : null}

          <DialogFooter>
            <Button type="button" variant="text" onClick={() => handleOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={createUserMutation.isPending}>
              {createUserMutation.isPending ? "Creating..." : "Create credentials"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function todayIsoDate(): string {
  return new Date().toLocaleDateString("en-CA");
}

export function PoliciesPage({ asOfDate, openCreateUser = false }: PoliciesPageProps) {
  const navigate = useNavigate();
  const defaultToday = todayIsoDate();
  const effectiveCheckDate = asOfDate || defaultToday;

  const dateFilterId = useId();
  const uploadTitleId = useId();
  const uploadCatId = useId();
  const uploadVerId = useId();
  const uploadDateId = useId();
  const uploadFileId = useId();
  const editNameId = useId();
  const editMaxId = useId();
  const editReceiptId = useId();
  const editRoleId = useId();
  const editDateId = useId();
  const searchQueryId = useId();
  const searchCatId = useId();
  const newRuleCodeId = useId();
  const newRuleNameId = useId();
  const newRuleCatId = useId();
  const newRulePolicyId = useId();
  const newRuleMaxId = useId();
  const newRuleReceiptId = useId();
  const newRuleRoleId = useId();
  const newRuleDateId = useId();

  const [pollingPolicyId, setPollingPolicyId] = useState<string | null>(null);
  const [createUserOpen, setCreateUserOpen] = useState(openCreateUser);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [createRuleOpen, setCreateRuleOpen] = useState(false);

  const [searchQueryText, setSearchQueryText] = useState("");
  const [searchCategory, setSearchCategory] = useState("all");
  const [searchError, setSearchError] = useState<string | null>(null);

  const [ruleVerifyFilter, setRuleVerifyFilter] = useState<"all" | "verified" | "draft">("all");
  const [includeInactiveRules, setIncludeInactiveRules] = useState(false);

  const [newRuleCode, setNewRuleCode] = useState("");
  const [newRuleName, setNewRuleName] = useState("");
  const [newRuleCategory, setNewRuleCategory] = useState("lodging");
  const [newRuleCurrency, setNewRuleCurrency] = useState("INR");
  const [newRulePolicy, setNewRulePolicy] = useState("none");
  const [newRuleMaxAmount, setNewRuleMaxAmount] = useState("");
  const [newRuleReceiptOver, setNewRuleReceiptOver] = useState("");
  const [newRuleRole, setNewRuleRole] = useState<UserRole>("reviewer");
  const [newRuleEffectiveDate, setNewRuleEffectiveDate] = useState(defaultToday);
  const [newRuleError, setNewRuleError] = useState<string | null>(null);

  useEffect(() => {
    if (openCreateUser) {
      setCreateUserOpen(true);
    }
  }, [openCreateUser]);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadCategory, setUploadCategory] = useState("lodging");
  const [uploadVersion, setUploadVersion] = useState("2.2");
  const [uploadEffectiveDate, setUploadEffectiveDate] = useState(defaultToday);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadStage, setUploadStage] = useState<PolicyUploadStage>("idle");
  const [uploadPercent, setUploadPercent] = useState(0);
  const [lastIngestionSummary, setLastIngestionSummary] = useState<{
    title: string;
    status: PolicyStatus;
    error?: string | null;
    pagesExtracted?: number;
    chunksIndexed?: number;
    rulesCount?: number;
  } | null>(null);
  const pendingIngestionMetaRef = useRef<{
    policyId: string;
    title: string;
    pagesExtracted: number;
    chunksIndexed: number;
    rulesCount: number;
  } | null>(null);

  const [editingRule, setEditingRule] = useState<Rule | null>(null);
  const [editName, setEditName] = useState("");
  const [editMaxAmount, setEditMaxAmount] = useState("");
  const [editReceiptOver, setEditReceiptOver] = useState("");
  const [editRole, setEditRole] = useState<UserRole>("reviewer");
  const [editEffectiveDate, setEditEffectiveDate] = useState(defaultToday);
  const [editError, setEditError] = useState<string | null>(null);
  const [confirmDeletePolicy, setConfirmDeletePolicy] = useState<PolicyDoc | null>(null);
  const [confirmDeleteRule, setConfirmDeleteRule] = useState<Rule | null>(null);

  const policiesQuery = usePoliciesListQuery();
  const rulesQuery = useRulesListQuery({
    asOfDate: asOfDate || undefined,
    isVerified:
      ruleVerifyFilter === "verified" ? true : ruleVerifyFilter === "draft" ? false : undefined,
    includeInactive: includeInactiveRules || undefined,
  });

  const handleIngestionSettled = useCallback((policy: PolicyDoc) => {
    setPollingPolicyId(null);
    const meta = pendingIngestionMetaRef.current;
    const matched = meta && meta.policyId === policy.id ? meta : null;
    if (matched) {
      pendingIngestionMetaRef.current = null;
    }
    if (policy.status === "indexed") {
      setLastIngestionSummary({
        title: policy.title,
        status: "indexed",
        pagesExtracted: matched?.pagesExtracted,
        chunksIndexed: matched?.chunksIndexed,
        rulesCount: matched?.rulesCount,
      });
      toast.success(`Policy ${policy.title} is ready for compliance checks.`);
    } else if (policy.status === "failed") {
      setLastIngestionSummary({
        title: policy.title,
        status: "failed",
        error: policy.ingestionError,
      });
    }
  }, []);
  const pollingQuery = usePolicyIngestionPollQuery(pollingPolicyId, handleIngestionSettled);

  const uploadMutation = useUploadPolicyMutation();
  const deactivateMutation = useDeactivatePolicyMutation();
  const activateMutation = useActivatePolicyMutation();
  const deletePolicyMutation = useDeletePolicyMutation();
  const retryIngestMutation = useRetryPolicyIngestMutation();
  const searchMutation = usePolicySearchMutation();
  const createRuleMutation = useCreateRuleMutation();
  const verifyRuleMutation = useVerifyRuleMutation();
  const toggleRuleActiveMutation = useToggleRuleActiveMutation();
  const deleteRuleMutation = useDeleteRuleMutation();
  const saveRuleVersionMutation = useSaveRuleVersionMutation();

  const policies = policiesQuery.data ?? [];
  const rules = rulesQuery.data ?? [];
  const activeIdsForDate = useMemo(
    () => resolveActivePolicyIdsByDate(policies, effectiveCheckDate),
    [effectiveCheckDate, policies],
  );

  const showPoliciesSkeleton = useDelayedLoading(policiesQuery.isLoading);
  const showRulesSkeleton = useDelayedLoading(rulesQuery.isLoading);

  const handleDateFilterChange = (nextDate: string) => {
    void navigate({
      to: "/policies",
      search: {
        asOfDate: nextDate || undefined,
      },
    });
  };

  const resetUploadProgress = useCallback(() => {
    setUploadStage("idle");
    setUploadPercent(0);
  }, []);

  const handleUploadDialogChange = (open: boolean) => {
    setUploadOpen(open);
    if (!open) {
      resetUploadProgress();
      setUploadError(null);
    }
  };

  const handleUploadSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setUploadError(null);
    const trimmedTitle = uploadTitle.trim();
    if (!trimmedTitle) {
      setUploadError("Enter a policy title.");
      return;
    }
    if (!uploadFile) {
      setUploadError("Choose a policy document (PDF, DOCX, MD, or TXT).");
      return;
    }

    setLastIngestionSummary(null);
    setUploadPercent(0);
    setUploadStage("uploading");
    try {
      const result = await uploadMutation.mutateAsync({
        title: trimmedTitle,
        category: uploadCategory,
        version: uploadVersion.trim() || "1.0",
        effectiveDate: uploadEffectiveDate,
        file: uploadFile,
        onProgress: (pct) => setUploadPercent(pct),
        onStageChange: (stage) => setUploadStage(stage),
      });
      const summary = {
        policyId: result.uploaded.id,
        title: result.uploaded.title || trimmedTitle,
        pagesExtracted: result.ingestion.pagesExtracted,
        chunksIndexed: result.ingestion.chunksIndexed,
        rulesCount: result.ingestion.extractedRules.length,
      };
      if (result.ingestion.status === "indexed") {
        setPollingPolicyId(null);
        setLastIngestionSummary({
          title: summary.title,
          status: "indexed",
          pagesExtracted: summary.pagesExtracted,
          chunksIndexed: summary.chunksIndexed,
          rulesCount: summary.rulesCount,
        });
        toast.success(
          `Indexed ${summary.title} (${summary.rulesCount} ${summary.rulesCount === 1 ? "rule" : "rules"} drafted).`,
        );
      } else if (result.ingestion.status === "failed") {
        setPollingPolicyId(null);
        setLastIngestionSummary({
          title: summary.title,
          status: "failed",
          error: "Ingestion failed while extracting policy text.",
        });
      } else {
        pendingIngestionMetaRef.current = summary;
        setPollingPolicyId(result.uploaded.id);
      }
      setUploadOpen(false);
      setUploadTitle("");
      setUploadFile(null);
      resetUploadProgress();
    } catch {
      resetUploadProgress();
      // Inline ErrorState displays uploadMutation.error
    }
  };

  const openEditRule = (rule: Rule) => {
    setEditingRule(rule);
    setEditName(rule.name);
    setEditMaxAmount(rule.maxAmount !== null ? String(rule.maxAmount) : "");
    setEditReceiptOver(rule.requiresReceiptOver !== null ? String(rule.requiresReceiptOver) : "");
    setEditRole(rule.approvalRoleRequired);
    setEditEffectiveDate(rule.effectiveDate);
    setEditError(null);
  };

  const handleSaveRuleVersion = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingRule) {
      return;
    }
    setEditError(null);
    const trimmedName = editName.trim();
    if (trimmedName.length < 2) {
      setEditError("Rule name must be at least 2 characters.");
      return;
    }

    const parsedMax = editMaxAmount.trim() === "" ? null : Number(editMaxAmount);
    if (parsedMax !== null && (!Number.isFinite(parsedMax) || parsedMax < 0)) {
      setEditError("Enter a valid non-negative cap amount.");
      return;
    }

    const parsedReceipt = editReceiptOver.trim() === "" ? null : Number(editReceiptOver);
    if (parsedReceipt !== null && (!Number.isFinite(parsedReceipt) || parsedReceipt < 0)) {
      setEditError("Enter a valid receipt threshold.");
      return;
    }

    try {
      await saveRuleVersionMutation.mutateAsync({
        previousRule: editingRule,
        nextValues: {
          name: trimmedName,
          maxAmount: parsedMax,
          requiresReceiptOver: parsedReceipt,
          approvalRoleRequired: editRole,
          effectiveDate: editEffectiveDate,
        },
      });
      toast.success(`Saved new version of ${editingRule.ruleCode}.`);
      setEditingRule(null);
    } catch {
      // Inline ErrorState displays saveRuleVersionMutation.error
    }
  };

  const handleSearchPolicies = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = searchQueryText.trim();
    if (trimmed.length < 2) {
      setSearchError("Enter at least 2 characters to search policies.");
      return;
    }
    setSearchError(null);
    try {
      await searchMutation.mutateAsync({
        query: trimmed,
        topK: 5,
        category: searchCategory !== "all" ? searchCategory : undefined,
        effectiveOn: asOfDate || undefined,
      });
    } catch {
      // Displayed inline via searchMutation.error
    }
  };

  const handleCreateRuleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setNewRuleError(null);
    const trimmedCode = newRuleCode.trim();
    const trimmedName = newRuleName.trim();
    if (trimmedCode.length < 2) {
      setNewRuleError("Rule code must be at least 2 characters.");
      return;
    }
    if (trimmedName.length < 2) {
      setNewRuleError("Rule name must be at least 2 characters.");
      return;
    }
    const parsedMax = newRuleMaxAmount.trim() === "" ? null : Number(newRuleMaxAmount);
    if (parsedMax !== null && (!Number.isFinite(parsedMax) || parsedMax < 0)) {
      setNewRuleError("Enter a valid non-negative cap amount.");
      return;
    }
    const parsedReceipt = newRuleReceiptOver.trim() === "" ? null : Number(newRuleReceiptOver);
    if (parsedReceipt !== null && (!Number.isFinite(parsedReceipt) || parsedReceipt < 0)) {
      setNewRuleError("Enter a valid receipt threshold.");
      return;
    }

    try {
      await createRuleMutation.mutateAsync({
        policyId: newRulePolicy !== "none" ? newRulePolicy : null,
        ruleCode: trimmedCode,
        name: trimmedName,
        category: newRuleCategory,
        currency: newRuleCurrency,
        maxAmount: parsedMax,
        requiresReceiptOver: parsedReceipt,
        approvalRoleRequired: newRuleRole,
        effectiveDate: newRuleEffectiveDate,
        isActive: true,
        conditionsJson: {},
      });
      setCreateRuleOpen(false);
      setNewRuleCode("");
      setNewRuleName("");
      setNewRuleMaxAmount("");
      setNewRuleReceiptOver("");
      toast.success(`Rule ${trimmedCode} created.`);
    } catch {
      // Displayed inline via createRuleMutation.error
    }
  };

  const handleRetryIngest = async (policy: PolicyDoc) => {
    setLastIngestionSummary(null);
    setPollingPolicyId(policy.id);
    try {
      const result = await retryIngestMutation.mutateAsync(policy.id);
      const summary = {
        policyId: policy.id,
        title: policy.title,
        pagesExtracted: result.pagesExtracted,
        chunksIndexed: result.chunksIndexed,
        rulesCount: result.extractedRules.length,
      };
      if (result.status === "indexed") {
        setPollingPolicyId(null);
        setLastIngestionSummary({
          title: summary.title,
          status: "indexed",
          pagesExtracted: summary.pagesExtracted,
          chunksIndexed: summary.chunksIndexed,
          rulesCount: summary.rulesCount,
        });
        toast.success(`Indexed ${summary.title}.`);
      } else if (result.status === "failed") {
        setPollingPolicyId(null);
        setLastIngestionSummary({
          title: summary.title,
          status: "failed",
          error: "Retry ingestion failed.",
        });
      } else {
        pendingIngestionMetaRef.current = summary;
      }
    } catch {
      setPollingPolicyId(null);
    }
  };

  const handleVerifyRule = (rule: Rule) => {
    verifyRuleMutation.mutate(rule.id, {
      onSuccess: () => {
        toast.success(`Verified ${rule.ruleCode}.`);
      },
    });
  };

  const handleDeactivatePolicy = (policy: PolicyDoc) => {
    deactivateMutation.mutate(policy.id, {
      onSuccess: () => {
        toast.success(`Deactivated ${policy.title}.`);
      },
    });
  };

  const handleActivatePolicy = (policy: PolicyDoc) => {
    activateMutation.mutate(policy.id, {
      onSuccess: () => {
        toast.success(`Reactivated ${policy.title}.`);
      },
    });
  };

  const handleConfirmDeletePolicy = async () => {
    if (!confirmDeletePolicy) {
      return;
    }
    const target = confirmDeletePolicy;
    try {
      await deletePolicyMutation.mutateAsync(target.id);
      setConfirmDeletePolicy(null);
      toast.success(`Deleted ${target.title} (v${target.version}).`);
    } catch {
      // Displayed inline via deletePolicyMutation.error
    }
  };

  const handleToggleRuleActive = (rule: Rule) => {
    const nextActive = !rule.isActive;
    toggleRuleActiveMutation.mutate(
      { ruleId: rule.id, isActive: nextActive },
      {
        onSuccess: () => {
          toast.success(`${nextActive ? "Activated" : "Deactivated"} ${rule.ruleCode}.`);
        },
        onError: (err) => {
          toast.error(err instanceof Error ? err.message : "Could not update rule status.");
        },
      },
    );
  };

  const handleConfirmDeleteRule = async () => {
    if (!confirmDeleteRule) {
      return;
    }
    const target = confirmDeleteRule;
    try {
      await deleteRuleMutation.mutateAsync(target.id);
      setConfirmDeleteRule(null);
      toast.success(`Deleted ${target.ruleCode}.`);
    } catch {
      // Displayed inline via deleteRuleMutation.error
    }
  };

  const activePollingPolicy =
    pollingQuery.data &&
    (pollingQuery.data.status === "uploaded" || pollingQuery.data.status === "ingesting")
      ? pollingQuery.data
      : (policies.find((p) => p.status === "uploaded" || p.status === "ingesting") ?? null);

  return (
    <section className="space-y-12">
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <PageTitle title="What does the system believe?" mockFeature="policy_management" />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="outline" onClick={() => setCreateUserOpen(true)}>
            Create user
          </Button>
          <Button type="button" variant="primary" onClick={() => setUploadOpen(true)}>
            Upload
          </Button>
        </div>
      </div>

      {/* Policy documents section */}
      <section aria-labelledby="policies-docs-heading" className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex items-baseline gap-3">
            <h2
              id="policies-docs-heading"
              className="font-mono text-meta uppercase tracking-wider text-ink-2"
            >
              Policy documents
            </h2>
            <MockMarker feature="policy_ingestion" />
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor={dateFilterId} className="font-mono text-meta text-ink-2">
              Active on date
            </label>
            <Input
              id={dateFilterId}
              type="date"
              value={asOfDate ?? ""}
              onChange={(event) => handleDateFilterChange(event.target.value)}
              className="w-44 font-mono text-meta"
            />
            {asOfDate ? (
              <Button
                type="button"
                variant="text"
                size="compact"
                onClick={() => handleDateFilterChange("")}
              >
                Reset
              </Button>
            ) : null}
          </div>
        </div>

        {activePollingPolicy ? (
          <div
            role="status"
            aria-live="polite"
            className="space-y-2 border border-line bg-paper-2 px-4 py-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <Dot
                tone="medium"
                state="pulse"
                label={`${activePollingPolicy.title} — ${formatPolicyIngestionStage(activePollingPolicy.status, activePollingPolicy.ingestionStage).detailLabel}`}
                className="font-mono text-meta"
              />
              <span className="font-mono text-meta text-ink-2">
                {sanitizeFilename(activePollingPolicy.filename)}
              </span>
            </div>
            <p className="font-mono text-meta text-ink-2">
              Pipeline: Uploaded → Extracting text → Indexing chunks &amp; drafting rules → Ready
            </p>
          </div>
        ) : lastIngestionSummary ? (
          <div
            role="status"
            aria-live="polite"
            className="flex flex-wrap items-center justify-between gap-4 border border-line bg-paper-2 px-4 py-3"
          >
            <div className="flex flex-wrap items-center gap-3">
              <Dot
                tone={lastIngestionSummary.status === "indexed" ? "low" : "high"}
                state="solid"
                label={lastIngestionSummary.status === "indexed" ? "Ready" : "Failed"}
                className="font-mono text-meta"
              />
              <span className="text-body text-ink">
                {lastIngestionSummary.status === "indexed"
                  ? `Indexed ${lastIngestionSummary.title}${
                      lastIngestionSummary.pagesExtracted !== undefined
                        ? `: ${lastIngestionSummary.pagesExtracted} pages · ${lastIngestionSummary.chunksIndexed ?? 0} chunks · ${lastIngestionSummary.rulesCount ?? 0} ${lastIngestionSummary.rulesCount === 1 ? "rule" : "rules"} drafted.`
                        : "."
                    }`
                  : `${lastIngestionSummary.title} failed${lastIngestionSummary.error ? `: ${lastIngestionSummary.error}` : "."}`}
              </span>
            </div>
            <Button
              type="button"
              variant="text"
              size="compact"
              onClick={() => setLastIngestionSummary(null)}
            >
              Dismiss
            </Button>
          </div>
        ) : null}

        {policiesQuery.isError ? (
          <ErrorState
            message="Could not load policy documents."
            cause={policiesQuery.error instanceof Error ? policiesQuery.error.message : undefined}
            requestId={
              policiesQuery.error instanceof DocketApiError
                ? policiesQuery.error.requestId
                : undefined
            }
            onRetry={() => void policiesQuery.refetch()}
          />
        ) : null}

        {showPoliciesSkeleton ? (
          <div className="space-y-3 border-t border-line pt-4">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : null}

        {!policiesQuery.isLoading && !policiesQuery.isError ? (
          policies.length === 0 ? (
            <Empty
              message="No policy documents uploaded."
              detail="Upload a policy PDF or markdown guide to index RAG chunks."
            />
          ) : (
            <>
              <ul aria-label="Policy documents list" className="border-t border-line md:hidden">
                {policies.map((policy) => {
                  const statusInfo = mapIngestionDot(policy.status, policy.ingestionStage);
                  const isActiveByDate = activeIdsForDate.has(policy.id);
                  return (
                    <li key={policy.id} className="space-y-2 border-b border-line py-4">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="font-semibold text-ink">{policy.title}</p>
                          <p className="truncate font-mono text-meta text-ink-2">
                            {sanitizeFilename(policy.filename)}
                          </p>
                        </div>
                        <Dot
                          tone={statusInfo.tone}
                          state={statusInfo.state}
                          label={statusInfo.label}
                          className="font-mono text-meta"
                        />
                      </div>
                      {policy.status === "uploaded" || policy.status === "ingesting" ? (
                        <p className="font-mono text-meta text-ink-2">{statusInfo.detail}</p>
                      ) : null}
                      <p className="font-mono text-meta text-ink-2">
                        v{policy.version} · {policy.category} · effective{" "}
                        {formatShortDate(policy.effectiveDate)} ·{" "}
                        {isActiveByDate
                          ? `active on ${effectiveCheckDate}`
                          : policy.effectiveDate > effectiveCheckDate
                            ? "scheduled"
                            : "superseded"}
                      </p>
                      {policy.status === "failed" && policy.ingestionError ? (
                        <p className="text-body text-ink-2">{policy.ingestionError}</p>
                      ) : null}
                      <div className="flex flex-wrap items-center gap-4">
                        {policy.status === "failed" ||
                        policy.status === "uploaded" ||
                        policy.status === "indexed" ? (
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            disabled={retryIngestMutation.isPending}
                            onClick={() => void handleRetryIngest(policy)}
                          >
                            {retryIngestMutation.isPending
                              ? "Ingesting..."
                              : policy.status === "failed"
                                ? "Retry ingestion"
                                : "Re-ingest"}
                          </Button>
                        ) : null}
                        {policy.isActive ? (
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            disabled={deactivateMutation.isPending}
                            onClick={() => handleDeactivatePolicy(policy)}
                          >
                            Deactivate
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            disabled={activateMutation.isPending}
                            onClick={() => handleActivatePolicy(policy)}
                          >
                            Reactivate
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="text"
                          size="compact"
                          className="text-risk-high"
                          disabled={deletePolicyMutation.isPending}
                          onClick={() => setConfirmDeletePolicy(policy)}
                        >
                          Delete
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>

              <Table aria-label="Policy documents" className="hidden md:table">
                <TableHeader>
                  <TableRow>
                    <TableHead>Document</TableHead>
                    <TableHead>Version</TableHead>
                    <TableHead>Effective</TableHead>
                    <TableHead>By date ({effectiveCheckDate})</TableHead>
                    <TableHead>Ingestion</TableHead>
                    <TableHead>Action</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {policies.map((policy) => {
                    const statusInfo = mapIngestionDot(policy.status, policy.ingestionStage);
                    const isActiveByDate = activeIdsForDate.has(policy.id);
                    return (
                      <TableRow key={policy.id}>
                        <TableCell>
                          <div className="space-y-0.5">
                            <div className="font-semibold text-ink">{policy.title}</div>
                            <div className="font-mono text-meta text-ink-2">
                              {policy.category} · {sanitizeFilename(policy.filename)}
                            </div>
                          </div>
                        </TableCell>
                        <TableCell className="font-mono text-meta">v{policy.version}</TableCell>
                        <TableCell className="font-mono text-meta">
                          {formatShortDate(policy.effectiveDate)}
                        </TableCell>
                        <TableCell className="font-mono text-meta text-ink-2">
                          {isActiveByDate
                            ? "active"
                            : !policy.isActive
                              ? "inactive"
                              : policy.effectiveDate > effectiveCheckDate
                                ? "scheduled"
                                : "superseded"}
                        </TableCell>
                        <TableCell>
                          <div className="space-y-1">
                            <Dot
                              tone={statusInfo.tone}
                              state={statusInfo.state}
                              label={statusInfo.label}
                              className="font-mono text-meta"
                            />
                            {policy.status === "uploaded" || policy.status === "ingesting" ? (
                              <p className="font-mono text-meta text-ink-2">{statusInfo.detail}</p>
                            ) : null}
                            {policy.status === "failed" && policy.ingestionError ? (
                              <p className="font-mono text-meta text-ink-2">
                                {policy.ingestionError}
                              </p>
                            ) : null}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap items-center gap-3">
                            {policy.status === "failed" ||
                            policy.status === "uploaded" ||
                            policy.status === "indexed" ? (
                              <Button
                                type="button"
                                variant="text"
                                size="compact"
                                disabled={retryIngestMutation.isPending}
                                onClick={() => void handleRetryIngest(policy)}
                              >
                                {retryIngestMutation.isPending
                                  ? "Ingesting..."
                                  : policy.status === "failed"
                                    ? "Retry ingestion"
                                    : "Re-ingest"}
                              </Button>
                            ) : null}
                            {policy.isActive ? (
                              <Button
                                type="button"
                                variant="text"
                                size="compact"
                                disabled={deactivateMutation.isPending}
                                onClick={() => handleDeactivatePolicy(policy)}
                              >
                                Deactivate
                              </Button>
                            ) : (
                              <Button
                                type="button"
                                variant="text"
                                size="compact"
                                disabled={activateMutation.isPending}
                                onClick={() => handleActivatePolicy(policy)}
                              >
                                Reactivate
                              </Button>
                            )}
                            <Button
                              type="button"
                              variant="text"
                              size="compact"
                              className="text-risk-high"
                              disabled={deletePolicyMutation.isPending}
                              onClick={() => setConfirmDeletePolicy(policy)}
                            >
                              Delete
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </>
          )
        ) : null}
      </section>

      <Hairline />

      {/* Semantic policy search section */}
      <section aria-labelledby="policies-search-heading" className="space-y-4">
        <h2
          id="policies-search-heading"
          className="font-mono text-meta uppercase tracking-wider text-ink-2"
        >
          Policy search
        </h2>

        <form
          onSubmit={handleSearchPolicies}
          noValidate
          className="grid gap-4 sm:grid-cols-12 sm:items-end"
        >
          <div className="sm:col-span-6">
            <Field id={searchQueryId} label="Search clauses">
              <Input
                id={searchQueryId}
                type="search"
                value={searchQueryText}
                placeholder="e.g. domestic lodging cap or receipt threshold"
                onChange={(e) => {
                  setSearchError(null);
                  setSearchQueryText(e.target.value);
                }}
              />
            </Field>
          </div>
          <div className="sm:col-span-3">
            <Field id={searchCatId} label="Category">
              <Select value={searchCategory} onValueChange={setSearchCategory}>
                <SelectTrigger id={searchCatId}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All categories</SelectItem>
                  {POLICY_CATEGORIES.map((cat) => (
                    <SelectItem key={cat} value={cat}>
                      {cat}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          </div>
          <div className="flex items-center gap-2 sm:col-span-3">
            <Button type="submit" variant="outline" disabled={searchMutation.isPending}>
              {searchMutation.isPending ? "Searching..." : "Search"}
            </Button>
            {searchMutation.data ? (
              <Button
                type="button"
                variant="text"
                size="compact"
                onClick={() => {
                  setSearchQueryText("");
                  searchMutation.reset();
                }}
              >
                Clear
              </Button>
            ) : null}
          </div>
        </form>

        {searchError ? (
          <p role="alert" className="text-body text-ink">
            {searchError}
          </p>
        ) : null}

        {searchMutation.isError ? (
          <ErrorState
            message="Policy search failed."
            cause={searchMutation.error instanceof Error ? searchMutation.error.message : undefined}
            requestId={
              searchMutation.error instanceof DocketApiError
                ? searchMutation.error.requestId
                : undefined
            }
          />
        ) : null}

        {searchMutation.data ? (
          searchMutation.data.hits.length === 0 ? (
            <Empty
              message="No matching policy clauses."
              detail="Try a broader phrase or clear the category or effective-date filter."
            />
          ) : (
            <ul aria-label="Policy search results" className="border-t border-line">
              {searchMutation.data.hits.map((hit) => (
                <li key={hit.chunkId} className="space-y-1 border-b border-line py-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-body font-semibold text-ink">
                      {hit.policyTitle} (v{hit.version}) · {hit.section} · p.{hit.pageNumber}
                    </span>
                    <span className="font-mono text-meta tabular-nums text-ink-2">
                      {Math.round(hit.score * 100)}% match · {hit.category}
                    </span>
                  </div>
                  <p className="text-body text-ink-2">{hit.content}</p>
                </li>
              ))}
            </ul>
          )
        ) : null}
      </section>

      <Hairline />

      {/* Extracted rules section */}
      <section aria-labelledby="policies-rules-heading" className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-baseline gap-3">
            <h2
              id="policies-rules-heading"
              className="font-mono text-meta uppercase tracking-wider text-ink-2"
            >
              Extracted rules
            </h2>
            <MockMarker feature="structured_rules" />
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Select
              value={ruleVerifyFilter}
              onValueChange={(v) => setRuleVerifyFilter(v as "all" | "verified" | "draft")}
            >
              <SelectTrigger aria-label="Rule verification filter" className="w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All states</SelectItem>
                <SelectItem value="verified">Verified only</SelectItem>
                <SelectItem value="draft">Needs verify</SelectItem>
              </SelectContent>
            </Select>
            <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 font-mono text-meta text-ink-2">
              <input
                type="checkbox"
                checked={includeInactiveRules}
                onChange={(e) => setIncludeInactiveRules(e.target.checked)}
                className="h-4 w-4 accent-ink"
              />
              Include inactive
            </label>
            <Button type="button" variant="outline" onClick={() => setCreateRuleOpen(true)}>
              New rule
            </Button>
          </div>
        </div>

        {rulesQuery.isError ? (
          <ErrorState
            message="Could not load extracted rules."
            cause={rulesQuery.error instanceof Error ? rulesQuery.error.message : undefined}
            requestId={
              rulesQuery.error instanceof DocketApiError ? rulesQuery.error.requestId : undefined
            }
            onRetry={() => void rulesQuery.refetch()}
          />
        ) : null}

        {showRulesSkeleton ? (
          <div className="space-y-3 border-t border-line pt-4">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : null}

        {!rulesQuery.isLoading && !rulesQuery.isError ? (
          rules.length === 0 ? (
            <Empty
              message="No active rules match this date."
              detail="Adjust the active date filter or upload a policy to extract rules."
            />
          ) : (
            <>
              <ul aria-label="Extracted rules list" className="border-t border-line md:hidden">
                {rules.map((rule) => (
                  <li key={rule.id} className="space-y-2 border-b border-line py-4">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="font-semibold text-ink">{rule.name}</p>
                        <p className="font-mono text-meta text-ink-2">
                          {rule.ruleCode} · {rule.category}
                        </p>
                      </div>
                      <Dot
                        tone={rule.isVerified ? "low" : "medium"}
                        label={rule.isVerified ? "Verified" : "Draft"}
                        className="font-mono text-meta"
                      />
                    </div>
                    <p className="font-mono text-meta text-ink-2 tabular-nums">
                      Cap:{" "}
                      {rule.maxAmount !== null
                        ? formatAmount(rule.maxAmount, rule.currency)
                        : "None"}{" "}
                      · Receipt over{" "}
                      {rule.requiresReceiptOver !== null
                        ? formatAmount(rule.requiresReceiptOver, rule.currency)
                        : "Any"}{" "}
                      · Role {rule.approvalRoleRequired} · Effective{" "}
                      {formatShortDate(rule.effectiveDate)}
                    </p>
                    <div className="flex flex-wrap items-center gap-4">
                      {!rule.isVerified ? (
                        <Button
                          type="button"
                          variant="text"
                          size="compact"
                          disabled={verifyRuleMutation.isPending}
                          onClick={() => handleVerifyRule(rule)}
                        >
                          Verify
                        </Button>
                      ) : null}
                      <Button
                        type="button"
                        variant="text"
                        size="compact"
                        onClick={() => openEditRule(rule)}
                      >
                        Edit
                      </Button>
                      <Button
                        type="button"
                        variant="text"
                        size="compact"
                        disabled={toggleRuleActiveMutation.isPending}
                        onClick={() => handleToggleRuleActive(rule)}
                      >
                        {rule.isActive ? "Deactivate" : "Activate"}
                      </Button>
                      <Button
                        type="button"
                        variant="text"
                        size="compact"
                        className="text-risk-high"
                        disabled={deleteRuleMutation.isPending}
                        onClick={() => setConfirmDeleteRule(rule)}
                      >
                        Delete
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>

              <Table aria-label="Extracted rules" className="hidden md:table">
                <TableHeader>
                  <TableRow>
                    <TableHead>Rule</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Limit</TableHead>
                    <TableHead>Receipt over</TableHead>
                    <TableHead>Approval</TableHead>
                    <TableHead>Effective</TableHead>
                    <TableHead>State</TableHead>
                    <TableHead>Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rules.map((rule) => (
                    <TableRow key={rule.id}>
                      <TableCell>
                        <div className="space-y-0.5">
                          <div className="font-semibold text-ink">{rule.name}</div>
                          <div className="font-mono text-meta text-ink-2">{rule.ruleCode}</div>
                        </div>
                      </TableCell>
                      <TableCell className="font-mono text-meta">{rule.category}</TableCell>
                      <TableCell className="font-mono text-meta tabular-nums">
                        {rule.maxAmount !== null
                          ? formatAmount(rule.maxAmount, rule.currency)
                          : "—"}
                      </TableCell>
                      <TableCell className="font-mono text-meta tabular-nums">
                        {rule.requiresReceiptOver !== null
                          ? formatAmount(rule.requiresReceiptOver, rule.currency)
                          : "—"}
                      </TableCell>
                      <TableCell className="font-mono text-meta">
                        {rule.approvalRoleRequired}
                      </TableCell>
                      <TableCell className="font-mono text-meta">
                        {formatShortDate(rule.effectiveDate)}
                      </TableCell>
                      <TableCell>
                        <Dot
                          tone={rule.isVerified ? "low" : "medium"}
                          label={rule.isVerified ? "Verified" : "Needs verify"}
                          className="font-mono text-meta"
                        />
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap items-center gap-3">
                          {!rule.isVerified ? (
                            <Button
                              type="button"
                              variant="text"
                              size="compact"
                              disabled={verifyRuleMutation.isPending}
                              onClick={() => handleVerifyRule(rule)}
                            >
                              Verify
                            </Button>
                          ) : null}
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            onClick={() => openEditRule(rule)}
                          >
                            Edit
                          </Button>
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            disabled={toggleRuleActiveMutation.isPending}
                            onClick={() => handleToggleRuleActive(rule)}
                          >
                            {rule.isActive ? "Deactivate" : "Activate"}
                          </Button>
                          <Button
                            type="button"
                            variant="text"
                            size="compact"
                            className="text-risk-high"
                            disabled={deleteRuleMutation.isPending}
                            onClick={() => setConfirmDeleteRule(rule)}
                          >
                            Delete
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </>
          )
        ) : null}
      </section>

      {/* Upload policy dialog */}
      <Dialog open={uploadOpen} onOpenChange={handleUploadDialogChange}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Upload policy document</DialogTitle>
            <DialogDescription>
              Uploading triggers extraction and vector indexing for compliance checks.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleUploadSubmit} noValidate className="space-y-4">
            <Field id={uploadTitleId} label="Title">
              <Input
                id={uploadTitleId}
                type="text"
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                placeholder="India Travel & Lodging Policy"
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id={uploadCatId} label="Category">
                <Select value={uploadCategory} onValueChange={setUploadCategory}>
                  <SelectTrigger id={uploadCatId}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {POLICY_CATEGORIES.map((cat) => (
                      <SelectItem key={cat} value={cat}>
                        {cat}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              <Field id={uploadVerId} label="Version">
                <Input
                  id={uploadVerId}
                  type="text"
                  value={uploadVersion}
                  onChange={(e) => setUploadVersion(e.target.value)}
                />
              </Field>
            </div>
            <Field id={uploadDateId} label="Effective date">
              <Input
                id={uploadDateId}
                type="date"
                value={uploadEffectiveDate}
                onChange={(e) => setUploadEffectiveDate(e.target.value)}
              />
            </Field>
            <Field id={uploadFileId} label="Policy file">
              <Input
                id={uploadFileId}
                type="file"
                accept=".pdf,.docx,.md,.txt"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              />
            </Field>

            {uploadError ? (
              <p role="alert" className="text-body text-ink">
                {uploadError}
              </p>
            ) : null}

            {uploadMutation.isError ? (
              <ErrorState
                message="Could not upload policy."
                cause={
                  uploadMutation.error instanceof Error ? uploadMutation.error.message : undefined
                }
                requestId={
                  uploadMutation.error instanceof DocketApiError
                    ? uploadMutation.error.requestId
                    : undefined
                }
              />
            ) : null}

            {uploadMutation.isPending ? (
              <div
                role="status"
                aria-live="polite"
                className="space-y-2 border border-line bg-paper-2 p-3"
              >
                <div className="space-y-1.5">
                  <Dot
                    tone={uploadStage === "uploading" ? "medium" : "low"}
                    state={uploadStage === "uploading" ? "pulse" : "solid"}
                    label={
                      uploadStage === "uploading"
                        ? `Uploading file (${uploadPercent}%)`
                        : "Uploaded (100%)"
                    }
                    className="font-mono text-meta"
                  />
                  {uploadStage === "uploading" ? (
                    <div className="h-0.5 w-full bg-line" aria-hidden="true">
                      <div
                        className="h-full bg-ink transition-[width] duration-150"
                        style={{ width: `${Math.max(4, Math.min(100, uploadPercent))}%` }}
                      />
                    </div>
                  ) : null}
                </div>
                <Dot
                  tone={
                    uploadStage === "extracting"
                      ? "low"
                      : uploadStage === "uploaded"
                        ? "medium"
                        : "neutral"
                  }
                  state={
                    uploadStage === "extracting"
                      ? "solid"
                      : uploadStage === "uploaded"
                        ? "pulse"
                        : "empty"
                  }
                  label={
                    uploadStage === "uploading"
                      ? "Save PDF to policy storage"
                      : uploadStage === "uploaded"
                        ? "Saved · preparing extraction"
                        : "Saved to policy storage"
                  }
                  className="font-mono text-meta"
                />
                <Dot
                  tone={uploadStage === "extracting" ? "medium" : "neutral"}
                  state={uploadStage === "extracting" ? "pulse" : "empty"}
                  label={
                    uploadStage === "extracting"
                      ? "Extracting text, indexing vectors & drafting rules..."
                      : "Extract text, index vectors & draft rules"
                  }
                  className="font-mono text-meta"
                />
              </div>
            ) : null}

            <DialogFooter>
              <Button
                type="button"
                variant="text"
                disabled={uploadMutation.isPending}
                onClick={() => handleUploadDialogChange(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={uploadMutation.isPending}>
                {uploadMutation.isPending
                  ? uploadStage === "uploading"
                    ? `Uploading (${uploadPercent}%)...`
                    : uploadStage === "uploaded"
                      ? "Uploaded · preparing..."
                      : "Extracting & indexing..."
                  : "Upload and ingest"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit rule creates a new active rule version */}
      <Dialog open={Boolean(editingRule)} onOpenChange={(open) => !open && setEditingRule(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit rule {editingRule?.ruleCode}</DialogTitle>
            <DialogDescription>
              Saving retires the current rule and creates a new active rule version.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveRuleVersion} noValidate className="space-y-4">
            <Field id={editNameId} label="Rule name">
              <Input
                id={editNameId}
                type="text"
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id={editMaxId} label="Max amount (INR)">
                <Input
                  id={editMaxId}
                  type="number"
                  step="1"
                  value={editMaxAmount}
                  onChange={(e) => setEditMaxAmount(e.target.value)}
                  className="font-mono tabular-nums"
                />
              </Field>
              <Field id={editReceiptId} label="Receipt required over">
                <Input
                  id={editReceiptId}
                  type="number"
                  step="1"
                  value={editReceiptOver}
                  onChange={(e) => setEditReceiptOver(e.target.value)}
                  className="font-mono tabular-nums"
                />
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id={editRoleId} label="Approval role">
                <Select value={editRole} onValueChange={(v) => setEditRole(v as UserRole)}>
                  <SelectTrigger id={editRoleId}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="reviewer">reviewer</SelectItem>
                    <SelectItem value="admin">admin</SelectItem>
                    <SelectItem value="employee">employee</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <Field id={editDateId} label="Effective date">
                <Input
                  id={editDateId}
                  type="date"
                  value={editEffectiveDate}
                  onChange={(e) => setEditEffectiveDate(e.target.value)}
                />
              </Field>
            </div>

            {editError ? (
              <p role="alert" className="text-body text-ink">
                {editError}
              </p>
            ) : null}

            {saveRuleVersionMutation.isError ? (
              <ErrorState
                message="Could not save new rule version."
                cause={
                  saveRuleVersionMutation.error instanceof Error
                    ? saveRuleVersionMutation.error.message
                    : undefined
                }
                requestId={
                  saveRuleVersionMutation.error instanceof DocketApiError
                    ? saveRuleVersionMutation.error.requestId
                    : undefined
                }
              />
            ) : null}

            <DialogFooter>
              <Button type="button" variant="text" onClick={() => setEditingRule(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saveRuleVersionMutation.isPending}>
                {saveRuleVersionMutation.isPending ? "Saving..." : "Save version"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Create new rule dialog */}
      <Dialog open={createRuleOpen} onOpenChange={setCreateRuleOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create policy rule</DialogTitle>
            <DialogDescription>
              Define a deterministic rule threshold evaluated alongside RAG policy evidence.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateRuleSubmit} noValidate className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id={newRuleCodeId} label="Rule code" required>
                <Input
                  id={newRuleCodeId}
                  type="text"
                  value={newRuleCode}
                  placeholder="LODGING_CAP_IN"
                  className="font-mono"
                  onChange={(e) => setNewRuleCode(e.target.value)}
                />
              </Field>
              <Field id={newRuleCatId} label="Category" required>
                <Select value={newRuleCategory} onValueChange={setNewRuleCategory}>
                  <SelectTrigger id={newRuleCatId}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {POLICY_CATEGORIES.map((cat) => (
                      <SelectItem key={cat} value={cat}>
                        {cat}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>
            <Field id={newRuleNameId} label="Rule name" required>
              <Input
                id={newRuleNameId}
                type="text"
                value={newRuleName}
                placeholder="Domestic hotel cap"
                onChange={(e) => setNewRuleName(e.target.value)}
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field id={newRuleMaxId} label="Max amount">
                <Input
                  id={newRuleMaxId}
                  type="number"
                  step="1"
                  value={newRuleMaxAmount}
                  className="font-mono tabular-nums"
                  onChange={(e) => setNewRuleMaxAmount(e.target.value)}
                />
              </Field>
              <Field id={newRuleReceiptId} label="Receipt over">
                <Input
                  id={newRuleReceiptId}
                  type="number"
                  step="1"
                  value={newRuleReceiptOver}
                  className="font-mono tabular-nums"
                  onChange={(e) => setNewRuleReceiptOver(e.target.value)}
                />
              </Field>
              <Field id="new-rule-currency" label="Currency">
                <Select value={newRuleCurrency} onValueChange={setNewRuleCurrency}>
                  <SelectTrigger id="new-rule-currency">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CURRENCIES.map((code) => (
                      <SelectItem key={code} value={code}>
                        {code}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id={newRuleRoleId} label="Approval role">
                <Select value={newRuleRole} onValueChange={(v) => setNewRuleRole(v as UserRole)}>
                  <SelectTrigger id={newRuleRoleId}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="reviewer">reviewer</SelectItem>
                    <SelectItem value="admin">admin</SelectItem>
                    <SelectItem value="employee">employee</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <Field id={newRuleDateId} label="Effective date">
                <Input
                  id={newRuleDateId}
                  type="date"
                  value={newRuleEffectiveDate}
                  onChange={(e) => setNewRuleEffectiveDate(e.target.value)}
                />
              </Field>
            </div>
            <Field id={newRulePolicyId} label="Source policy document">
              <Select value={newRulePolicy} onValueChange={setNewRulePolicy}>
                <SelectTrigger id={newRulePolicyId}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">Standalone rule</SelectItem>
                  {policies.map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {p.title} (v{p.version})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>

            {newRuleError ? (
              <p role="alert" className="text-body text-ink">
                {newRuleError}
              </p>
            ) : null}

            {createRuleMutation.isError ? (
              <ErrorState
                message="Could not create rule."
                cause={
                  createRuleMutation.error instanceof Error
                    ? createRuleMutation.error.message
                    : undefined
                }
                requestId={
                  createRuleMutation.error instanceof DocketApiError
                    ? createRuleMutation.error.requestId
                    : undefined
                }
              />
            ) : null}

            <DialogFooter>
              <Button type="button" variant="text" onClick={() => setCreateRuleOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={createRuleMutation.isPending}>
                {createRuleMutation.isPending ? "Creating..." : "Create rule"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(confirmDeletePolicy)}
        onOpenChange={(open) => {
          if (!open && !deletePolicyMutation.isPending) {
            setConfirmDeletePolicy(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete policy document?</DialogTitle>
            <DialogDescription>
              This permanently removes {confirmDeletePolicy?.title} (v{confirmDeletePolicy?.version}
              ), its FAISS vectors, stored file, and unverified draft rules. Verified rules are
              preserved.
            </DialogDescription>
          </DialogHeader>
          {deletePolicyMutation.isError ? (
            <ErrorState
              message="Could not delete policy."
              cause={
                deletePolicyMutation.error instanceof Error
                  ? deletePolicyMutation.error.message
                  : undefined
              }
              requestId={
                deletePolicyMutation.error instanceof DocketApiError
                  ? deletePolicyMutation.error.requestId
                  : undefined
              }
            />
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="text"
              disabled={deletePolicyMutation.isPending}
              onClick={() => setConfirmDeletePolicy(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={deletePolicyMutation.isPending}
              onClick={() => void handleConfirmDeletePolicy()}
            >
              {deletePolicyMutation.isPending ? "Deleting..." : "Delete policy"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(confirmDeleteRule)}
        onOpenChange={(open) => {
          if (!open && !deleteRuleMutation.isPending) {
            setConfirmDeleteRule(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete rule {confirmDeleteRule?.ruleCode}?</DialogTitle>
            <DialogDescription>
              This removes the rule from future policy evaluations. You can recreate it or re-ingest
              the source policy later.
            </DialogDescription>
          </DialogHeader>
          {deleteRuleMutation.isError ? (
            <ErrorState
              message="Could not delete rule."
              cause={
                deleteRuleMutation.error instanceof Error
                  ? deleteRuleMutation.error.message
                  : undefined
              }
              requestId={
                deleteRuleMutation.error instanceof DocketApiError
                  ? deleteRuleMutation.error.requestId
                  : undefined
              }
            />
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="text"
              disabled={deleteRuleMutation.isPending}
              onClick={() => setConfirmDeleteRule(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={deleteRuleMutation.isPending}
              onClick={() => void handleConfirmDeleteRule()}
            >
              {deleteRuleMutation.isPending ? "Deleting..." : "Delete rule"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <CreateUserDialog
        open={createUserOpen}
        onOpenChange={(nextOpen) => {
          setCreateUserOpen(nextOpen);
          if (!nextOpen && openCreateUser) {
            void navigate({
              to: "/policies",
              search: { asOfDate: asOfDate || undefined },
              replace: true,
            });
          }
        }}
      />
    </section>
  );
}
