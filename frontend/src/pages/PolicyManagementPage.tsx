import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, Plus, Search, Upload, UserPlus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiError, docketApi } from "../api/client";
import { EmptyStateGraphic } from "../components/Graphics";
import { MotionCard, StaggerGrid } from "../components/MotionPrimitives";
import { PolicyStatusBadge } from "../components/StatusBadge";
import { useAuth } from "../context/AuthContext";
import type {
  PolicyOut,
  PolicyRuleOut,
  PolicySearchHitOut,
  UserRole,
} from "../types/api";

export function PolicyManagementPage() {
  const { token } = useAuth();
  const [policies, setPolicies] = useState<PolicyOut[]>([]);
  const [rules, setRules] = useState<PolicyRuleOut[]>([]);
  const [searchHits, setSearchHits] = useState<PolicySearchHitOut[]>([]);

  // Policy upload form
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("lodging");
  const [version, setVersion] = useState("v1.0");
  const [effectiveDate, setEffectiveDate] = useState("2026-01-01");
  const [policyFile, setPolicyFile] = useState<File | null>(null);

  // Handbook search form
  const [searchQuery, setSearchQuery] = useState("");
  const [searchCategory, setSearchCategory] = useState("");
  const [searchEffectiveOn, setSearchEffectiveOn] = useState("");

  // Rule verification filter & collapsible forms
  const [ruleVerifyFilter, setRuleVerifyFilter] = useState<"all" | "pending" | "verified">("all");
  const [showNewRuleForm, setShowNewRuleForm] = useState(false);
  const [showUserForm, setShowUserForm] = useState(false);

  const [newRuleCode, setNewRuleCode] = useState("");
  const [newRuleName, setNewRuleName] = useState("");
  const [newRuleCategory, setNewRuleCategory] = useState("lodging");
  const [newRuleMax, setNewRuleMax] = useState("");
  const [newRuleReceipt, setNewRuleReceipt] = useState("");
  const [newRuleRole, setNewRuleRole] = useState<UserRole>("reviewer");
  const [newRuleDate, setNewRuleDate] = useState("2026-01-01");

  // Team member form
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserName, setNewUserName] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<UserRole>("reviewer");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!token) return;
    try {
      const isVerifiedParam =
        ruleVerifyFilter === "pending"
          ? false
          : ruleVerifyFilter === "verified"
            ? true
            : null;
      const [policyList, ruleList] = await Promise.all([
        docketApi.listPolicies(token, false),
        docketApi.listRules(token, { is_verified: isVerifiedParam }),
      ]);
      setPolicies(Array.isArray(policyList) ? policyList : []);
      setRules(Array.isArray(ruleList) ? ruleList : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load policies and rules.");
    }
  }, [token, ruleVerifyFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleUploadPolicy(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !policyFile) {
      setError("Please select a policy file (.pdf, .docx, .md, or .txt).");
      return;
    }
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const uploaded = await docketApi.uploadPolicy(token, {
        title,
        category,
        version,
        effective_date: effectiveDate,
        file: policyFile,
      });
      const ingested = await docketApi.ingestPolicy(token, uploaded.id);
      setNotice(
        `Uploaded '${uploaded.title}' (${ingested.chunks_indexed} sections indexed, ${ingested.extracted_rules.length} draft rules extracted).`
      );
      setTitle("");
      setPolicyFile(null);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Policy upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDrainPolicyQueue() {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await docketApi.drainPolicyWorker(token);
      setNotice(`Processed ${res.processed_count} uploaded policy document(s).`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to process uploaded policies.");
    } finally {
      setBusy(false);
    }
  }

  async function handleIngestPolicy(policyId: string) {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await docketApi.ingestPolicy(token, policyId);
      setNotice(
        `Updated '${res.title}' (${res.chunks_indexed} sections, ${res.extracted_rules.length} draft rules).`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to re-process policy.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeactivatePolicy(policyId: string) {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await docketApi.deactivatePolicy(token, policyId);
      setNotice("Policy version archived.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to archive policy.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSearchPolicies(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !searchQuery.trim()) return;
    setError(null);
    setBusy(true);
    try {
      const res = await docketApi.searchPolicies(token, {
        query: searchQuery.trim(),
        top_k: 5,
        category: searchCategory.trim() || null,
        effective_on: searchEffectiveOn || null,
      });
      setSearchHits(Array.isArray(res.hits) ? res.hits : []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Policy search failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyRule(ruleId: string) {
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const verified = await docketApi.verifyRule(token, ruleId);
      setNotice(`Approved rule ${verified.name} (${verified.rule_code}); now active.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to approve rule.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateRule(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const created = await docketApi.createRule(token, {
        rule_code: newRuleCode.trim(),
        name: newRuleName.trim(),
        category: newRuleCategory,
        max_amount: newRuleMax || null,
        currency: "USD",
        requires_receipt_over: newRuleReceipt || null,
        approval_role_required: newRuleRole,
        effective_date: newRuleDate,
      });
      setNotice(`Added draft rule ${created.name} (pending approval).`);
      setNewRuleCode("");
      setNewRuleName("");
      setNewRuleMax("");
      setNewRuleReceipt("");
      setShowNewRuleForm(false);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create rule.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const created = await docketApi.adminCreateUser(token, {
        email: newUserEmail.trim(),
        full_name: newUserName.trim(),
        password: newUserPassword,
        role: newUserRole,
      });
      setNotice(`Added ${created.full_name} (${created.role}) to workspace.`);
      setNewUserEmail("");
      setNewUserName("");
      setNewUserPassword("");
      setShowUserForm(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add team member.");
    } finally {
      setBusy(false);
    }
  }

  const indexedPoliciesCount = policies.filter((p) => p.status === "indexed").length;
  const verifiedRulesCount = rules.filter((r) => r.is_verified).length;
  const pendingRulesCount = rules.filter((r) => !r.is_verified).length;

  return (
    <div className="flex flex-col gap-5">
      <StaggerGrid className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Policy Documents</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {policies.length}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">{indexedPoliciesCount} active</div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Spending Rules</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {rules.length}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Limits &amp; receipt rules</div>
        </MotionCard>

        <MotionCard className="border-[#059669]/25 bg-[#059669]/4 p-4">
          <div className="text-xs font-medium text-[#047857]">Approved Rules</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#059669]">
            {verifiedRulesCount}
          </div>
          <div className="mt-1 text-[11px] text-[#047857]">Enforced automatically</div>
        </MotionCard>

        <MotionCard className="p-4">
          <div className="text-xs font-medium text-[#6B7280]">Pending Approval</div>
          <div className="num mt-1.5 font-['Space_Grotesk'] text-2xl font-bold text-[#111418]">
            {pendingRulesCount}
          </div>
          <div className="mt-1 text-[11px] text-[#9CA3AF]">Draft limits to review</div>
        </MotionCard>
      </StaggerGrid>

      <AnimatePresence>
        {error && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="rounded-lg border border-[#111418]/25 bg-[#FFFFFF] px-4 py-3 text-xs font-medium text-[#111418]"
          >
            {error}
          </motion.div>
        )}
        {notice && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="flex items-center gap-2 rounded-lg border border-[#059669]/30 bg-[#059669]/8 px-4 py-3 text-xs font-medium text-[#047857]"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0 text-[#059669]" />
            <span>{notice}</span>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="card-flat rounded-xl p-5">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-[#111418]">Upload Company Policy</h2>
              <p className="mt-0.5 text-xs text-[#6B7280]">
                Upload handbooks (.pdf, .docx, .md, .txt) to extract spending limits automatically.
              </p>
            </div>
            <button
              type="button"
              className="btn-outline py-1 text-xs"
              disabled={busy}
              onClick={() => void handleDrainPolicyQueue()}
            >
              Process Queued Policies
            </button>
          </div>

          <form onSubmit={handleUploadPolicy} className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <div className="col-span-full">
              <label htmlFor="pol-title" className="mb-1 block text-xs font-semibold text-[#374151]">
                Policy Title
              </label>
              <input
                id="pol-title"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Global Travel & Expense Policy"
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="pol-category" className="mb-1 block text-xs font-semibold text-[#374151]">
                Primary Category
              </label>
              <input
                id="pol-category"
                required
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="pol-version" className="mb-1 block text-xs font-semibold text-[#374151]">
                Version
              </label>
              <input
                id="pol-version"
                required
                value={version}
                onChange={(e) => setVersion(e.target.value)}
                className="input-clean mono"
              />
            </div>

            <div>
              <label htmlFor="pol-date" className="mb-1 block text-xs font-semibold text-[#374151]">
                Effective Date
              </label>
              <input
                id="pol-date"
                type="date"
                required
                value={effectiveDate}
                onChange={(e) => setEffectiveDate(e.target.value)}
                className="input-clean"
              />
            </div>

            <div>
              <label htmlFor="pol-file" className="mb-1 block text-xs font-semibold text-[#374151]">
                Policy File
              </label>
              <div className="flex items-center gap-2 rounded-lg border border-dashed border-[#D1D5DB] bg-[#F8F9FB] px-2.5 py-2">
                <Upload className="h-4 w-4 shrink-0 text-[#6B7280]" />
                <input
                  id="pol-file"
                  type="file"
                  accept=".pdf,.docx,.md,.txt"
                  onChange={(e) => setPolicyFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-[#374151]"
                />
              </div>
            </div>

            <div className="col-span-full">
              <button type="submit" className="btn-accent w-full py-2.5" disabled={busy}>
                {busy ? "Uploading..." : "Upload Policy"}
              </button>
            </div>
          </form>
        </div>

        <div className="card-flat rounded-xl p-5">
          <div className="mb-4">
            <h2 className="text-base font-bold text-[#111418]">Search Policy Handbook</h2>
            <p className="mt-0.5 text-xs text-[#6B7280]">
              Look up rules and exact sections across all active policy documents.
            </p>
          </div>

          <form onSubmit={handleSearchPolicies} className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <div className="col-span-full">
              <label htmlFor="handbook-query" className="mb-1 block text-xs font-semibold text-[#374151]">
                Search Topic or Question
              </label>
              <input
                id="handbook-query"
                required
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="hotel nightly cap and receipt threshold"
                className="input-clean"
              />
            </div>
            <div>
              <label htmlFor="handbook-cat" className="mb-1 block text-xs font-semibold text-[#374151]">
                Category (optional)
              </label>
              <input
                id="handbook-cat"
                value={searchCategory}
                onChange={(e) => setSearchCategory(e.target.value)}
                placeholder="lodging"
                className="input-clean"
              />
            </div>
            <div>
              <label htmlFor="handbook-date" className="mb-1 block text-xs font-semibold text-[#374151]">
                Effective Date (optional)
              </label>
              <input
                id="handbook-date"
                type="date"
                value={searchEffectiveOn}
                onChange={(e) => setSearchEffectiveOn(e.target.value)}
                className="input-clean"
              />
            </div>
            <div className="col-span-full">
              <button type="submit" className="btn-ink w-full py-2.5" disabled={busy}>
                <Search className="h-4 w-4" />
                <span>Search Handbook</span>
              </button>
            </div>
          </form>

          {searchHits.length > 0 && (
            <div className="mt-4 flex flex-col gap-2.5">
              {searchHits.map((hit) => (
                <div
                  key={hit.chunk_id}
                  className="rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-3.5"
                >
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <strong className="text-xs text-[#111418]">
                      {hit.policy_title} ({hit.version})
                    </strong>
                    <span className="rounded bg-[#059669]/10 px-2 py-0.5 text-[11px] font-semibold text-[#047857]">
                      {Math.round(Math.max(0, Math.min(1, hit.score)) * 100)}% match
                    </span>
                  </div>
                  <div className="text-[11px] text-[#6B7280]">
                    {hit.section} · Page {hit.page_number} · {hit.category}
                  </div>
                  <div className="mt-1.5 text-xs text-[#374151]">{hit.content}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card-flat rounded-xl p-5">
        <div className="mb-3">
          <h2 className="text-sm font-bold text-[#111418]">
            Policy Documents ({policies.length})
          </h2>
          <p className="text-xs text-[#6B7280]">
            Uploaded company policy files and their active status.
          </p>
        </div>
        {policies.length === 0 ? (
          <EmptyStateGraphic message="No policies uploaded yet." />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[#E5E7EB]">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-[#F8F9FB] text-[11px] font-semibold text-[#6B7280]">
                <tr>
                  <th className="px-3.5 py-2.5">Document</th>
                  <th className="px-3.5 py-2.5">Category &amp; Version</th>
                  <th className="px-3.5 py-2.5">Effective Date</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {policies.map((pol) => (
                  <tr key={pol.id} className="hover:bg-[#F8F9FB]">
                    <td className="px-3.5 py-2.5">
                      <div className="font-semibold text-[#111418]">{pol.title}</div>
                      <div className="text-[11px] text-[#6B7280]">{pol.filename}</div>
                    </td>
                    <td className="px-3.5 py-2.5 text-[#374151]">
                      <span className="capitalize">{pol.category}</span> · {pol.version}
                    </td>
                    <td className="num mono px-3.5 py-2.5 text-[#374151]">
                      {pol.effective_date}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <PolicyStatusBadge status={pol.status} />{" "}
                      {!pol.is_active && (
                        <span className="ml-1 rounded bg-[#F1F3F6] px-2 py-0.5 text-[10px] text-[#6B7280]">
                          Archived
                        </span>
                      )}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <div className="flex gap-2">
                        <button
                          type="button"
                          className="btn-outline py-1 text-xs"
                          disabled={busy}
                          onClick={() => void handleIngestPolicy(pol.id)}
                        >
                          Re-process
                        </button>
                        {pol.is_active && (
                          <button
                            type="button"
                            className="btn-outline py-1 text-xs"
                            disabled={busy}
                            onClick={() => void handleDeactivatePolicy(pol.id)}
                          >
                            Archive
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card-flat rounded-xl p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold text-[#111418]">
              Spending Limits &amp; Rules ({rules.length})
            </h2>
            <p className="text-xs text-[#6B7280]">
              Approve extracted limits before they apply to employee expense submissions.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter rules by verification status"
              value={ruleVerifyFilter}
              onChange={(e) =>
                setRuleVerifyFilter(e.target.value as "all" | "pending" | "verified")
              }
              className="input-clean w-auto"
            >
              <option value="all">All Rules</option>
              <option value="pending">Pending Approval</option>
              <option value="verified">Approved Rules</option>
            </select>
            <button
              type="button"
              className="btn-outline"
              onClick={() => setShowNewRuleForm((v) => !v)}
            >
              <Plus className="h-3.5 w-3.5" />
              <span>{showNewRuleForm ? "Close" : "Add Rule"}</span>
            </button>
          </div>
        </div>

        <AnimatePresence>
          {showNewRuleForm && (
            <motion.form
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              onSubmit={handleCreateRule}
              className="mb-4 grid grid-cols-1 gap-3 overflow-hidden rounded-lg border border-[#E5E7EB] bg-[#F8F9FB] p-4 sm:grid-cols-2"
            >
              <div>
                <label htmlFor="rule-code" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Rule Code
                </label>
                <input
                  id="rule-code"
                  required
                  value={newRuleCode}
                  onChange={(e) => setNewRuleCode(e.target.value)}
                  placeholder="MEALS_MAX_75"
                  className="input-clean mono"
                />
              </div>
              <div>
                <label htmlFor="rule-name" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Rule Name
                </label>
                <input
                  id="rule-name"
                  required
                  value={newRuleName}
                  onChange={(e) => setNewRuleName(e.target.value)}
                  placeholder="Daily Meal Cap"
                  className="input-clean"
                />
              </div>
              <div>
                <label htmlFor="rule-cat" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Category
                </label>
                <input
                  id="rule-cat"
                  required
                  value={newRuleCategory}
                  onChange={(e) => setNewRuleCategory(e.target.value)}
                  className="input-clean"
                />
              </div>
              <div>
                <label htmlFor="rule-max" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Maximum Amount (USD)
                </label>
                <input
                  id="rule-max"
                  type="number"
                  step="0.01"
                  value={newRuleMax}
                  onChange={(e) => setNewRuleMax(e.target.value)}
                  className="input-clean mono"
                />
              </div>
              <div>
                <label htmlFor="rule-receipt" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Receipt Required Over
                </label>
                <input
                  id="rule-receipt"
                  type="number"
                  step="0.01"
                  value={newRuleReceipt}
                  onChange={(e) => setNewRuleReceipt(e.target.value)}
                  className="input-clean mono"
                />
              </div>
              <div>
                <label htmlFor="rule-role" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Approver Role
                </label>
                <select
                  id="rule-role"
                  value={newRuleRole}
                  onChange={(e) => setNewRuleRole(e.target.value as UserRole)}
                  className="input-clean"
                >
                  <option value="reviewer">Finance Reviewer</option>
                  <option value="admin">Policy Admin</option>
                </select>
              </div>
              <div>
                <label htmlFor="rule-date" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Effective Date
                </label>
                <input
                  id="rule-date"
                  type="date"
                  required
                  value={newRuleDate}
                  onChange={(e) => setNewRuleDate(e.target.value)}
                  className="input-clean"
                />
              </div>
              <div className="flex items-end">
                <button type="submit" className="btn-accent w-full" disabled={busy}>
                  Save Draft Rule
                </button>
              </div>
            </motion.form>
          )}
        </AnimatePresence>

        {rules.length === 0 ? (
          <EmptyStateGraphic message="No spending rules match this filter." />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[#E5E7EB]">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-[#F8F9FB] text-[11px] font-semibold text-[#6B7280]">
                <tr>
                  <th className="px-3.5 py-2.5">Rule</th>
                  <th className="px-3.5 py-2.5">Category</th>
                  <th className="px-3.5 py-2.5">Limits</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {rules.map((rule) => (
                  <tr key={rule.id} className="hover:bg-[#F8F9FB]">
                    <td className="px-3.5 py-2.5">
                      <div className="font-semibold text-[#111418]">{rule.name}</div>
                      <div className="mono text-[11px] text-[#6B7280]">{rule.rule_code}</div>
                    </td>
                    <td className="px-3.5 py-2.5 capitalize text-[#374151]">{rule.category}</td>
                    <td className="num mono px-3.5 py-2.5 text-[#374151]">
                      Limit: <strong>{rule.max_amount ?? "—"}</strong> {rule.currency} · Receipt &gt;{" "}
                      {rule.requires_receipt_over ?? "—"}
                    </td>
                    <td className="px-3.5 py-2.5">
                      {rule.is_verified ? (
                        <span className="inline-flex items-center rounded-md border border-[#059669]/25 bg-[#059669]/10 px-2 py-0.5 text-[11px] font-semibold text-[#047857]">
                          Active
                        </span>
                      ) : (
                        <span className="inline-flex items-center rounded-md border border-[#111418]/20 bg-[#111418]/6 px-2 py-0.5 text-[11px] font-semibold text-[#111418]">
                          Needs Approval
                        </span>
                      )}
                    </td>
                    <td className="px-3.5 py-2.5">
                      {!rule.is_verified && (
                        <button
                          type="button"
                          className="btn-accent py-1 text-xs"
                          disabled={busy}
                          onClick={() => void handleVerifyRule(rule.id)}
                        >
                          Approve Rule
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card-flat rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold text-[#111418]">Team Access</h2>
            <p className="text-xs text-[#6B7280]">
              Add Employees, Finance Reviewers, or Policy Administrators to your workspace.
            </p>
          </div>
          <button
            type="button"
            className="btn-outline"
            onClick={() => setShowUserForm((v) => !v)}
          >
            <UserPlus className="h-3.5 w-3.5" />
            <span>{showUserForm ? "Close" : "Add Team Member"}</span>
          </button>
        </div>

        <AnimatePresence>
          {showUserForm && (
            <motion.form
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              onSubmit={handleCreateUser}
              className="mt-4 grid grid-cols-1 gap-3 overflow-hidden sm:grid-cols-2"
            >
              <div>
                <label htmlFor="prov-name" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Full Name
                </label>
                <input
                  id="prov-name"
                  required
                  value={newUserName}
                  onChange={(e) => setNewUserName(e.target.value)}
                  className="input-clean"
                />
              </div>
              <div>
                <label htmlFor="prov-email" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Work Email
                </label>
                <input
                  id="prov-email"
                  type="email"
                  required
                  value={newUserEmail}
                  onChange={(e) => setNewUserEmail(e.target.value)}
                  className="input-clean"
                />
              </div>
              <div>
                <label htmlFor="prov-pass" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Temporary Password
                </label>
                <input
                  id="prov-pass"
                  type="password"
                  required
                  minLength={8}
                  value={newUserPassword}
                  onChange={(e) => setNewUserPassword(e.target.value)}
                  className="input-clean"
                />
              </div>
              <div>
                <label htmlFor="prov-role" className="mb-1 block text-xs font-semibold text-[#374151]">
                  Role
                </label>
                <select
                  id="prov-role"
                  value={newUserRole}
                  onChange={(e) => setNewUserRole(e.target.value as UserRole)}
                  className="input-clean"
                >
                  <option value="employee">Employee</option>
                  <option value="reviewer">Finance Reviewer</option>
                  <option value="admin">Policy Admin</option>
                </select>
              </div>
              <div className="col-span-full">
                <button type="submit" className="btn-accent" disabled={busy}>
                  Create Team Member
                </button>
              </div>
            </motion.form>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
