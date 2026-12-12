import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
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
  useDeactivatePolicyMutation,
  usePoliciesListQuery,
  usePolicyIngestionPollQuery,
  useRulesListQuery,
  useSaveRuleVersionMutation,
  useUploadPolicyMutation,
  useVerifyRuleMutation,
} from "@/features/policies/usePolicies";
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

function mapIngestionDot(status: PolicyStatus): {
  tone: DotTone;
  state: DotState;
  label: string;
} {
  switch (status) {
    case "uploaded":
      return { tone: "neutral", state: "empty", label: "Queued" };
    case "ingesting":
      return { tone: "medium", state: "pulse", label: "Indexing" };
    case "indexed":
      return { tone: "low", state: "solid", label: "Ready" };
    case "failed":
      return { tone: "high", state: "solid", label: "Failed" };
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
            Create login credentials for an employee or administrator.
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

export function PoliciesPage({ asOfDate, openCreateUser = false }: PoliciesPageProps) {
  const navigate = useNavigate();
  const effectiveCheckDate = asOfDate || "2026-12-10";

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

  const [pollingPolicyId, setPollingPolicyId] = useState<string | null>(null);
  const [createUserOpen, setCreateUserOpen] = useState(openCreateUser);
  const [uploadOpen, setUploadOpen] = useState(false);

  useEffect(() => {
    if (openCreateUser) {
      setCreateUserOpen(true);
    }
  }, [openCreateUser]);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadCategory, setUploadCategory] = useState("lodging");
  const [uploadVersion, setUploadVersion] = useState("2.2");
  const [uploadEffectiveDate, setUploadEffectiveDate] = useState("2026-12-10");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [editingRule, setEditingRule] = useState<Rule | null>(null);
  const [editName, setEditName] = useState("");
  const [editMaxAmount, setEditMaxAmount] = useState("");
  const [editReceiptOver, setEditReceiptOver] = useState("");
  const [editRole, setEditRole] = useState<UserRole>("reviewer");
  const [editEffectiveDate, setEditEffectiveDate] = useState("2026-12-10");
  const [editError, setEditError] = useState<string | null>(null);

  const policiesQuery = usePoliciesListQuery();
  const rulesQuery = useRulesListQuery({ asOfDate: asOfDate || undefined });

  const clearPolling = useCallback(() => {
    setPollingPolicyId(null);
  }, []);
  usePolicyIngestionPollQuery(pollingPolicyId, clearPolling);

  const uploadMutation = useUploadPolicyMutation();
  const deactivateMutation = useDeactivatePolicyMutation();
  const verifyRuleMutation = useVerifyRuleMutation();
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

  const handleUploadSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setUploadError(null);
    if (!uploadTitle.trim()) {
      setUploadError("Enter a policy title.");
      return;
    }
    if (!uploadFile) {
      setUploadError("Choose a policy document (PDF, MD, or TXT).");
      return;
    }

    try {
      const result = await uploadMutation.mutateAsync({
        title: uploadTitle.trim(),
        category: uploadCategory,
        version: uploadVersion.trim() || "1.0",
        effectiveDate: uploadEffectiveDate,
        file: uploadFile,
      });
      setPollingPolicyId(result.uploaded.id);
      setUploadOpen(false);
      setUploadTitle("");
      setUploadFile(null);
    } catch {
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
      setEditingRule(null);
    } catch {
      // Inline ErrorState displays saveRuleVersionMutation.error
    }
  };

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
                  const statusInfo = mapIngestionDot(policy.status);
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
                      <p className="font-mono text-meta text-ink-2">
                        v{policy.version} · {policy.category} · effective{" "}
                        {formatShortDate(policy.effectiveDate)} ·{" "}
                        {isActiveByDate
                          ? `active on ${effectiveCheckDate}`
                          : policy.effectiveDate > effectiveCheckDate
                            ? "scheduled"
                            : "superseded"}
                      </p>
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
                    const statusInfo = mapIngestionDot(policy.status);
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
                          <Dot
                            tone={statusInfo.tone}
                            state={statusInfo.state}
                            label={statusInfo.label}
                            className="font-mono text-meta"
                          />
                        </TableCell>
                        <TableCell>
                          {policy.isActive ? (
                            <Button
                              type="button"
                              variant="text"
                              size="compact"
                              disabled={deactivateMutation.isPending}
                              onClick={() => deactivateMutation.mutate(policy.id)}
                            >
                              Deactivate
                            </Button>
                          ) : (
                            <span className="font-mono text-meta text-ink-2">—</span>
                          )}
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

      {/* Extracted rules section */}
      <section aria-labelledby="policies-rules-heading" className="space-y-6">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <h2
            id="policies-rules-heading"
            className="font-mono text-meta uppercase tracking-wider text-ink-2"
          >
            Extracted rules
          </h2>
          <MockMarker feature="structured_rules" />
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
                      · Effective {formatShortDate(rule.effectiveDate)}
                    </p>
                    <div className="flex items-center gap-4">
                      {!rule.isVerified ? (
                        <Button
                          type="button"
                          variant="text"
                          size="compact"
                          disabled={verifyRuleMutation.isPending}
                          onClick={() => verifyRuleMutation.mutate(rule.id)}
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
                        <div className="flex items-center gap-3">
                          {!rule.isVerified ? (
                            <Button
                              type="button"
                              variant="text"
                              size="compact"
                              disabled={verifyRuleMutation.isPending}
                              onClick={() => verifyRuleMutation.mutate(rule.id)}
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
      <Dialog open={uploadOpen} onOpenChange={setUploadOpen}>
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
                accept=".pdf,.md,.txt"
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

            <DialogFooter>
              <Button type="button" variant="text" onClick={() => setUploadOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={uploadMutation.isPending}>
                {uploadMutation.isPending ? "Uploading..." : "Upload and ingest"}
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
