import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { type ConfigProposalDto, type ConfigProposalItemDto, orgConfigApi } from "@/api/orgConfig";
import {
  Button,
  Empty,
  Field,
  Hairline,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@/ui";

function formatJson(obj: Record<string, unknown> | null): string {
  if (!obj) return "—";
  return JSON.stringify(obj, null, 2);
}

function itemOpTone(op: ConfigProposalItemDto["operation"]): string {
  if (op === "conflict") return "text-risk-high border-risk-high/40";
  if (op === "create") return "text-ink border-ink/40";
  if (op === "update") return "text-risk-mid border-risk-mid/40";
  return "text-ink-2 border-line";
}

export function ProposalsTab() {
  const qc = useQueryClient();
  const [selectedPolicyId, setSelectedPolicyId] = useState("");
  const [incremental, setIncremental] = useState(true);
  const [activeProposalId, setActiveProposalId] = useState<string | null>(null);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [draftJson, setDraftJson] = useState("");

  const policiesQuery = useQuery({
    queryKey: ["org", "indexed-policies"],
    queryFn: orgConfigApi.listIndexedPolicies,
  });
  const proposalsQuery = useQuery({
    queryKey: ["org", "proposals"],
    queryFn: () => orgConfigApi.listProposals(),
  });

  const proposals = proposalsQuery.data ?? [];
  const indexedPolicies = (policiesQuery.data ?? []).filter((p) => p.status === "indexed");
  const activeProposal: ConfigProposalDto | undefined =
    proposals.find((p) => p.id === activeProposalId) ?? proposals[0];

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["org", "proposals"] });
    void qc.invalidateQueries({ queryKey: ["org", "categories"] });
    void qc.invalidateQueries({ queryKey: ["org", "fields"] });
    void qc.invalidateQueries({ queryKey: ["org", "approval-policies"] });
    void qc.invalidateQueries({ queryKey: ["org", "versions"] });
    void qc.invalidateQueries({ queryKey: ["org", "profile"] });
  };

  const compileMut = useMutation({
    mutationFn: orgConfigApi.compileProposal,
    onSuccess: (created) => {
      toast.success(`Compiled ${created.items.length} item(s) via ${created.compiler_engine}.`);
      setActiveProposalId(created.id);
      void qc.invalidateQueries({ queryKey: ["org", "proposals"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const reviewMut = useMutation({
    mutationFn: ({
      proposalId,
      itemId,
      body,
    }: {
      proposalId: string;
      itemId: string;
      body: {
        status?: "pending" | "approved" | "rejected";
        proposed_payload_json?: Record<string, unknown>;
        allow_unverified?: boolean;
      };
    }) => orgConfigApi.reviewProposalItem(proposalId, itemId, body),
    onSuccess: () => {
      setEditingItemId(null);
      setDraftJson("");
      void qc.invalidateQueries({ queryKey: ["org", "proposals"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const bulkMut = useMutation({
    mutationFn: ({ proposalId, action }: { proposalId: string; action: "approve" | "reject" }) =>
      orgConfigApi.bulkDecideProposal(proposalId, { action, only_verified: true }),
    onSuccess: () => {
      toast.success("Updated pending verified items.");
      void qc.invalidateQueries({ queryKey: ["org", "proposals"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const publishMut = useMutation({
    mutationFn: (proposalId: string) =>
      orgConfigApi.publishProposal(proposalId, { publish_org_version: true }),
    onSuccess: (res) => {
      const total = Object.values(res.applied_counts).reduce((a, b) => a + b, 0);
      toast.success(
        res.published_config_version
          ? `Published ${total} item(s) as org config v${res.published_config_version}.`
          : `Published ${total} item(s).`,
      );
      invalidateAll();
    },
    onError: (err) => toast.error(err.message),
  });

  const rejectPropMut = useMutation({
    mutationFn: (proposalId: string) => orgConfigApi.rejectProposal(proposalId),
    onSuccess: () => {
      toast.success("Proposal rejected.");
      void qc.invalidateQueries({ queryKey: ["org", "proposals"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const approvedCount = activeProposal?.items.filter((it) => it.status === "approved").length ?? 0;
  const isEditable =
    activeProposal !== undefined &&
    activeProposal.status !== "published" &&
    activeProposal.status !== "rejected";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-4 border-b border-line pb-6">
        <div className="min-w-72 flex-1">
          <Field id="compile-policy" label="Compile indexed policy into staged proposal">
            <Select value={selectedPolicyId} onValueChange={setSelectedPolicyId}>
              <SelectTrigger id="compile-policy">
                <SelectValue
                  placeholder={
                    indexedPolicies.length ? "Choose an indexed policy…" : "No indexed policies yet"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                {indexedPolicies.map((pol) => (
                  <SelectItem key={pol.id} value={pol.id}>
                    {pol.title} ({pol.version}) — {pol.category}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
        </div>
        <div className="flex items-center gap-2 pb-2">
          <Switch id="inc-diff" checked={incremental} onCheckedChange={setIncremental} />
          <label htmlFor="inc-diff" className="text-meta text-ink-2">
            Incremental chunk diff
          </label>
        </div>
        <Button
          disabled={!selectedPolicyId || compileMut.isPending}
          onClick={() => compileMut.mutate({ policy_id: selectedPolicyId, incremental })}
        >
          {compileMut.isPending ? "Compiling…" : "Compile proposal"}
        </Button>
      </div>

      {proposals.length === 0 ? (
        <Empty
          message="No configuration proposals yet"
          detail="Select an indexed policy above to compile categories, fields, declarations, attachments, scoped rules, and approval chains for admin review."
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[260px_1fr]">
          <aside className="space-y-2 border-r border-line pr-4">
            <p className="font-mono text-meta uppercase text-ink-2">Staged proposals</p>
            {proposals.map((p) => {
              const selected = p.id === activeProposal?.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    setActiveProposalId(p.id);
                    setEditingItemId(null);
                  }}
                  className={`w-full border px-3 py-2 text-left transition-colors ${
                    selected ? "border-ink bg-paper-2" : "border-line hover:border-ink/40"
                  }`}
                >
                  <p className="truncate text-body font-medium text-ink">
                    {p.policy_title ?? "Policy"} ({p.policy_version})
                  </p>
                  <p className="font-mono text-meta text-ink-2">
                    {p.status} · {p.items.length} items · {p.compiler_engine}
                  </p>
                </button>
              );
            })}
          </aside>

          {activeProposal ? (
            <div className="space-y-5 min-w-0">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1">
                  <p className="text-body font-medium text-ink">
                    {activeProposal.summary ?? activeProposal.policy_title}
                  </p>
                  <p className="font-mono text-meta text-ink-2">
                    create: {activeProposal.diff_summary_json.create ?? 0} · update:{" "}
                    {activeProposal.diff_summary_json.update ?? 0} · conflict:{" "}
                    {activeProposal.diff_summary_json.conflict ?? 0} · unchanged:{" "}
                    {activeProposal.diff_summary_json.unchanged ?? 0} · skipped chunks:{" "}
                    {activeProposal.diff_summary_json.skipped_unchanged_chunks ?? 0}
                  </p>
                </div>

                {isEditable ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="outline"
                      size="compact"
                      disabled={bulkMut.isPending}
                      onClick={() =>
                        bulkMut.mutate({
                          proposalId: activeProposal.id,
                          action: "approve",
                        })
                      }
                    >
                      Approve verified
                    </Button>
                    <Button
                      variant="outline"
                      size="compact"
                      disabled={rejectPropMut.isPending}
                      onClick={() => rejectPropMut.mutate(activeProposal.id)}
                    >
                      Reject all
                    </Button>
                    <Button
                      size="compact"
                      disabled={approvedCount === 0 || publishMut.isPending}
                      onClick={() => publishMut.mutate(activeProposal.id)}
                    >
                      {publishMut.isPending ? "Publishing…" : `Publish approved (${approvedCount})`}
                    </Button>
                  </div>
                ) : (
                  <span className="border border-line px-2 py-1 font-mono text-meta text-ink-2">
                    {activeProposal.status}
                  </span>
                )}
              </div>

              {activeProposal.warnings_json.length > 0 ? (
                <div className="border border-risk-mid/40 bg-risk-mid/5 p-3 text-meta text-ink">
                  {activeProposal.warnings_json.map((w) => (
                    <p key={w}>{w}</p>
                  ))}
                </div>
              ) : null}

              <Hairline />

              <div className="space-y-4">
                {activeProposal.items.map((item) => {
                  const isEditing = editingItemId === item.id;
                  return (
                    <article key={item.id} className="space-y-3 border border-line bg-paper p-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-2 font-mono text-meta">
                            <span className="border border-line px-1.5 py-0.5 uppercase">
                              {item.item_type}
                            </span>
                            <span
                              className={`border px-1.5 py-0.5 uppercase ${itemOpTone(item.operation)}`}
                            >
                              {item.operation}
                            </span>
                            <span
                              className={
                                item.citation_verified ? "text-risk-low" : "text-risk-high"
                              }
                            >
                              {item.citation_verified ? "citation verified" : "unverified quote"}
                            </span>
                            <span className="text-ink-2">status: {item.status}</span>
                          </div>
                          <p className="text-body font-medium text-ink">{item.title}</p>
                          <p className="font-mono text-meta text-ink-2">
                            {item.target_key}
                            {item.source_section
                              ? ` · ${item.source_section} (p.${item.source_page ?? 1})`
                              : ""}
                          </p>
                        </div>

                        {isEditable && item.status !== "published" ? (
                          <div className="flex flex-wrap gap-2">
                            <Button
                              variant="outline"
                              size="compact"
                              onClick={() => {
                                if (isEditing) {
                                  setEditingItemId(null);
                                  setDraftJson("");
                                } else {
                                  setEditingItemId(item.id);
                                  setDraftJson(JSON.stringify(item.proposed_payload_json, null, 2));
                                }
                              }}
                            >
                              {isEditing ? "Cancel" : "Edit JSON"}
                            </Button>
                            <Button
                              variant="outline"
                              size="compact"
                              disabled={reviewMut.isPending}
                              onClick={() =>
                                reviewMut.mutate({
                                  proposalId: activeProposal.id,
                                  itemId: item.id,
                                  body: {
                                    status: "approved",
                                    allow_unverified: !item.citation_verified,
                                  },
                                })
                              }
                            >
                              Approve
                            </Button>
                            <Button
                              variant="outline"
                              size="compact"
                              disabled={reviewMut.isPending}
                              onClick={() =>
                                reviewMut.mutate({
                                  proposalId: activeProposal.id,
                                  itemId: item.id,
                                  body: { status: "rejected" },
                                })
                              }
                            >
                              Reject
                            </Button>
                          </div>
                        ) : null}
                      </div>

                      {item.source_excerpt ? (
                        <blockquote className="border-l-2 border-ink/30 pl-3 font-mono text-meta text-ink-2">
                          “{item.source_excerpt}”
                        </blockquote>
                      ) : null}

                      {isEditing ? (
                        <div className="space-y-2">
                          <Textarea
                            rows={8}
                            className="font-mono text-meta"
                            value={draftJson}
                            onChange={(e) => setDraftJson(e.target.value)}
                          />
                          <Button
                            size="compact"
                            disabled={reviewMut.isPending}
                            onClick={() => {
                              try {
                                const parsed = JSON.parse(draftJson) as Record<string, unknown>;
                                reviewMut.mutate({
                                  proposalId: activeProposal.id,
                                  itemId: item.id,
                                  body: { proposed_payload_json: parsed },
                                });
                              } catch (err) {
                                toast.error(
                                  err instanceof Error ? err.message : "Invalid JSON payload.",
                                );
                              }
                            }}
                          >
                            Save payload
                          </Button>
                        </div>
                      ) : (
                        <div className="grid gap-3 md:grid-cols-2">
                          <div className="space-y-1">
                            <p className="font-mono text-meta uppercase text-ink-2">
                              Existing live config
                            </p>
                            <pre className="overflow-x-auto border border-line bg-paper-2/40 p-2 font-mono text-meta text-ink-2">
                              {formatJson(item.existing_payload_json)}
                            </pre>
                          </div>
                          <div className="space-y-1">
                            <p className="font-mono text-meta uppercase text-ink-2">
                              Proposed config
                            </p>
                            <pre className="overflow-x-auto border border-line bg-paper-2/40 p-2 font-mono text-meta text-ink">
                              {formatJson(item.proposed_payload_json)}
                            </pre>
                          </div>
                        </div>
                      )}

                      {item.reviewer_note ? (
                        <p className="text-meta text-ink-2">Note: {item.reviewer_note}</p>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
