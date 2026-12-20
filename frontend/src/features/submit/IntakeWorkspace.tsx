import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import {
  type ClaimDraftDto,
  type DraftPatchBody,
  type IntakeWidgetDto,
  intakeApi,
} from "@/api/intake";
import { orgConfigApi } from "@/api/orgConfig";
import { DynamicFieldWidget } from "@/features/submit/DynamicFieldWidget";
import { formatAmount, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  ErrorState,
  Field,
  Hairline,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/ui";

export interface IntakeWorkspaceProps {
  initialDraftId?: string;
  onSubmitted: (claimId: string) => void;
}

const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "JPY", "AUD"] as const;

function sourceBadgeLabel(source?: string): string | null {
  switch (source) {
    case "ocr":
      return "OCR";
    case "user_text":
      return "Chat";
    case "widget_input":
      return "Edited";
    default:
      return null;
  }
}

export function IntakeWorkspace({ initialDraftId, onSubmitted }: IntakeWorkspaceProps) {
  const queryClient = useQueryClient();
  const [activeDraftId, setActiveDraftId] = useState<string | null>(initialDraftId ?? null);
  const [draft, setDraft] = useState<ClaimDraftDto | null>(null);
  const [messageInput, setMessageInput] = useState("");
  const [ackDiscrepancies, setAckDiscrepancies] = useState(false);
  const [summaryEdits, setSummaryEdits] = useState<Record<string, string>>({});
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const categoriesQuery = useQuery({
    queryKey: ["org", "categories", "active"],
    queryFn: async () => {
      const all = await orgConfigApi.listCategories();
      return all.filter((cat) => cat.is_active);
    },
    staleTime: 60_000,
  });

  const draftsListQuery = useQuery({
    queryKey: ["intake", "drafts"],
    queryFn: () => intakeApi.listDrafts("active"),
  });

  const createDraftMutation = useMutation({
    mutationFn: () => intakeApi.createDraft(),
    onSuccess: (created) => {
      setActiveDraftId(created.id);
      setDraft(created);
      setSummaryEdits({});
      setAckDiscrepancies(false);
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Could not start a new draft.");
    },
  });

  const loadDraftMutation = useMutation({
    mutationFn: (id: string) => intakeApi.getDraft(id),
    onSuccess: (loaded) => {
      setActiveDraftId(loaded.id);
      setDraft(loaded);
      setSummaryEdits({});
      setAckDiscrepancies(false);
    },
  });

  // Auto-create or load an initial draft once on mount
  const initializedRef = useRef(false);
  useEffect(() => {
    if (initializedRef.current) return;
    initializedRef.current = true;
    if (initialDraftId) {
      loadDraftMutation.mutate(initialDraftId);
    } else {
      createDraftMutation.mutate();
    }
  }, [createDraftMutation, initialDraftId, loadDraftMutation]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [draft?.messages.length]);

  const patchMutation = useMutation({
    mutationFn: ({ id, body }: { id: string; body: DraftPatchBody }) =>
      intakeApi.patchDraft(id, body),
    onSuccess: (updated) => {
      setDraft(updated);
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Could not save draft update.");
    },
  });

  const messageMutation = useMutation({
    mutationFn: ({ id, content }: { id: string; content: string }) =>
      intakeApi.sendMessage(id, content),
    onSuccess: (turn) => {
      setDraft(turn.draft);
      setMessageInput("");
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Could not process message.");
    },
  });

  const uploadMutation = useMutation({
    mutationFn: ({ id, file, documentType }: { id: string; file: File; documentType: string }) =>
      intakeApi.uploadDocument(id, file, documentType),
    onSuccess: (updated) => {
      setDraft(updated);
      toast.success("Document uploaded and scanned.");
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Document upload failed.");
    },
  });

  const deleteDocMutation = useMutation({
    mutationFn: ({ id, docId }: { id: string; docId: string }) =>
      intakeApi.deleteDocument(id, docId),
    onSuccess: (updated) => {
      setDraft(updated);
    },
  });

  const discardMutation = useMutation({
    mutationFn: (id: string) => intakeApi.discardDraft(id),
    onSuccess: () => {
      toast.success("Draft discarded.");
      setDraft(null);
      setActiveDraftId(null);
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
      createDraftMutation.mutate();
    },
  });

  const submitMutation = useMutation({
    mutationFn: (id: string) =>
      intakeApi.submitDraft(id, {
        acknowledge_discrepancies: ackDiscrepancies,
        enqueue_processing: false,
      }),
    onSuccess: (res) => {
      toast.success(`Submitted ${res.claim_number}. Starting automated audit.`);
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
      onSubmitted(res.claim_id);
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Could not submit claim.");
    },
  });

  const isBusy =
    patchMutation.isPending ||
    messageMutation.isPending ||
    uploadMutation.isPending ||
    submitMutation.isPending ||
    createDraftMutation.isPending;

  const commitPatch = (body: DraftPatchBody) => {
    if (!draft) return;
    patchMutation.mutate({ id: draft.id, body });
  };

  const handleWidgetChange = (widget: IntakeWidgetDto, nextValue: unknown) => {
    if (!draft) return;
    if (widget.target === "core") {
      commitPatch({ [widget.field_key]: nextValue } as DraftPatchBody);
    } else if (widget.target === "metadata") {
      commitPatch({ metadata_json: { [widget.field_key]: nextValue } });
    } else if (widget.target === "declaration") {
      commitPatch({ declarations_json: { [widget.field_key]: Boolean(nextValue) } });
    }
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft || !messageInput.trim() || messageMutation.isPending) return;
    messageMutation.mutate({ id: draft.id, content: messageInput.trim() });
  };

  const coreDraftValue = (fieldKey: string, fallback: string | null | undefined) =>
    summaryEdits[fieldKey] !== undefined ? summaryEdits[fieldKey] : (fallback ?? "");

  const commitCoreEdit = (fieldKey: string) => {
    if (!draft || summaryEdits[fieldKey] === undefined) return;
    const raw = summaryEdits[fieldKey].trim();
    const nextPatch: DraftPatchBody = {
      [fieldKey]: raw === "" ? null : raw,
    } as DraftPatchBody;
    setSummaryEdits((prev) => {
      const next = { ...prev };
      delete next[fieldKey];
      return next;
    });
    commitPatch(nextPatch);
  };

  const latestAssistantMsgId = [...(draft?.messages ?? [])]
    .reverse()
    .find((m) => m.role === "assistant")?.id;

  const unresolvedDiscrepancies = (draft?.discrepancies_json ?? []).filter((d) => !d.resolved);
  const categoryOptions = (categoriesQuery.data ?? []).map((cat) => ({
    value: cat.code,
    label: cat.label,
  }));

  if (createDraftMutation.isError && !draft) {
    return (
      <ErrorState
        message="Unable to start guided intake."
        cause={
          createDraftMutation.error instanceof Error ? createDraftMutation.error.message : undefined
        }
        onRetry={() => createDraftMutation.mutate()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-meta uppercase text-ink-2">Active drafts</span>
          {(draftsListQuery.data ?? []).slice(0, 5).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => loadDraftMutation.mutate(item.id)}
              className={`min-h-8 cursor-pointer border px-2.5 font-mono text-meta transition-colors ${
                item.id === activeDraftId
                  ? "border-ink bg-ink text-paper"
                  : "border-line bg-paper text-ink-2 hover:border-ink-2 hover:text-ink"
              }`}
            >
              {item.category ?? "New"} ·{" "}
              {item.total_amount ? formatAmount(Number(item.total_amount), item.currency) : "draft"}
            </button>
          ))}
        </div>
        <Button
          type="button"
          variant="outline"
          size="compact"
          disabled={isBusy}
          onClick={() => createDraftMutation.mutate()}
        >
          New draft
        </Button>
      </div>

      <div className="grid gap-8 lg:grid-cols-12">
        {/* Left pane: conversational intake + inline widgets */}
        <div className="flex flex-col border border-line bg-paper lg:col-span-7">
          <div className="flex items-center justify-between border-b border-line bg-paper-2/60 px-4 py-3">
            <div className="flex items-center gap-2">
              <Dot
                tone={draft?.can_submit ? "low" : "medium"}
                state={isBusy ? "pulse" : "solid"}
                label="Guided assistant"
                className="font-mono text-meta"
              />
            </div>
            {draft?.config_version ? (
              <span className="font-mono text-meta text-ink-2">
                Policy config v{draft.config_version}
              </span>
            ) : null}
          </div>

          <div className="min-h-96 max-h-[540px] flex-1 space-y-4 overflow-y-auto p-4">
            {(draft?.messages ?? []).map((msg) => {
              const isUser = msg.role === "user";
              const showWidgets =
                !isUser && msg.id === latestAssistantMsgId && msg.widgets_json.length > 0;
              return (
                <div key={msg.id} className={isUser ? "flex justify-end" : "space-y-3"}>
                  <div
                    className={
                      isUser
                        ? "max-w-[85%] border border-ink bg-ink px-3.5 py-2.5 text-body text-paper"
                        : "max-w-[92%] space-y-2 border border-line bg-paper-2/50 px-3.5 py-2.5 text-body text-ink"
                    }
                  >
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                    {msg.citations_json.length > 0 ? (
                      <ul className="space-y-1.5 border-t border-line pt-2">
                        {msg.citations_json.map((cit, idx) => (
                          <li
                            key={`${msg.id}-cit-${cit.chunkId ?? idx}`}
                            className="font-mono text-meta text-ink-2"
                          >
                            <span className="font-semibold text-ink">
                              {cit.document ?? "Policy"} {cit.version ?? ""}
                            </span>{" "}
                            · {cit.section ?? "General"} (p.{cit.page ?? 1})
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>

                  {showWidgets ? (
                    <div className="space-y-3 pl-1">
                      {msg.widgets_json.map((widget) => (
                        <DynamicFieldWidget
                          key={`${msg.id}-${widget.widget_id}`}
                          fieldKey={widget.field_key}
                          label={widget.label}
                          description={widget.description}
                          fieldType={widget.field_type}
                          widgetHint={widget.widget_hint}
                          required={widget.required}
                          options={widget.options}
                          value={widget.value}
                          sourceExcerpt={widget.source_excerpt}
                          disabled={isBusy}
                          onChange={(nextVal) => handleWidgetChange(widget, nextVal)}
                          onFileUpload={(file) => {
                            if (draft) {
                              uploadMutation.mutate({
                                id: draft.id,
                                file,
                                documentType: widget.document_type ?? widget.field_key,
                              });
                            }
                          }}
                          onConfirm={() => {
                            if (draft) submitMutation.mutate(draft.id);
                          }}
                        />
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })}
            <div ref={chatEndRef} />
          </div>

          <form onSubmit={handleSendMessage} className="space-y-2 border-t border-line p-3">
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.png,.jpg,.jpeg"
                aria-label="Upload receipt to draft"
                className="sr-only"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file && draft) {
                    uploadMutation.mutate({ id: draft.id, file, documentType: "invoice" });
                  }
                  e.target.value = "";
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="compact"
                disabled={!draft || isBusy}
                onClick={() => fileInputRef.current?.click()}
              >
                {uploadMutation.isPending ? "Scanning..." : "Attach receipt"}
              </Button>
              <Input
                value={messageInput}
                disabled={!draft || messageMutation.isPending}
                onChange={(e) => setMessageInput(e.target.value)}
                placeholder='e.g. "Hotel stay at Taj Mumbai for 2 nights, INR 8500 yesterday" or ask a policy question...'
                className="min-w-48 flex-1"
              />
              <Button
                type="submit"
                size="compact"
                disabled={!draft || !messageInput.trim() || isBusy}
              >
                Send
              </Button>
            </div>
          </form>
        </div>

        {/* Right pane: live editable claim summary */}
        <div className="space-y-5 border border-line bg-paper p-5 lg:col-span-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-lead font-semibold text-ink">Live claim summary</h2>
              <p className="font-mono text-meta text-ink-2">
                {draft?.contract
                  ? `${draft.contract.category_label} · ${draft.contract.tax_regime}`
                  : "Pick a category or upload a receipt"}
              </p>
            </div>
            <span
              className={`border px-2 py-1 font-mono text-meta ${
                draft?.can_submit
                  ? "border-ink bg-ink text-paper"
                  : "border-line bg-paper-2 text-ink-2"
              }`}
            >
              {draft?.can_submit
                ? "Ready"
                : `${
                    (draft?.core_missing_keys.length ?? 0) +
                    (draft?.contract?.missing_required_keys.length ?? 0) +
                    unresolvedDiscrepancies.length
                  } missing`}
            </span>
          </div>

          {unresolvedDiscrepancies.length > 0 ? (
            <div className="space-y-2 border border-ink bg-highlighter/70 p-3">
              <p className="font-mono text-meta font-semibold uppercase text-ink">
                Receipt vs. chat conflict
              </p>
              {unresolvedDiscrepancies.map((disc) => (
                <div
                  key={`${disc.field_key}-${String(disc.incoming_value)}`}
                  className="space-y-2 text-body"
                >
                  <p className="text-ink">
                    <strong>{disc.label}</strong>: kept{" "}
                    <span className="font-mono">{String(disc.current_value)}</span> (
                    {disc.current_source}) vs{" "}
                    <span className="font-mono">{String(disc.incoming_value)}</span> (
                    {disc.incoming_source})
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="compact"
                      variant="outline"
                      disabled={isBusy}
                      onClick={() =>
                        commitPatch({
                          resolve_discrepancies: [
                            { field_key: disc.field_key, resolution: "keep_current" },
                          ],
                        })
                      }
                    >
                      Keep {String(disc.current_value)}
                    </Button>
                    <Button
                      type="button"
                      size="compact"
                      disabled={isBusy}
                      onClick={() =>
                        commitPatch({
                          resolve_discrepancies: [
                            { field_key: disc.field_key, resolution: "accept_incoming" },
                          ],
                        })
                      }
                    >
                      Use {String(disc.incoming_value)}
                    </Button>
                  </div>
                </div>
              ))}
              <label className="flex items-center gap-2 pt-1 font-mono text-meta text-ink">
                <input
                  type="checkbox"
                  checked={ackDiscrepancies}
                  onChange={(e) => setAckDiscrepancies(e.target.checked)}
                />
                Acknowledge unresolved conflicts if submitting anyway
              </label>
            </div>
          ) : null}

          {(draft?.duplicate_warnings_json ?? []).length > 0 ? (
            <div className="space-y-1 border-l-2 border-ink bg-paper-2 p-3">
              <p className="font-mono text-meta font-semibold uppercase text-ink">
                Possible duplicate detected
              </p>
              {(draft?.duplicate_warnings_json ?? []).map((dup) => (
                <p key={dup.matched_claim_id} className="font-mono text-meta text-ink-2">
                  Matches {dup.matched_claim_number} ({dup.match_type},{" "}
                  {Math.round(dup.similarity_score * 100)}%)
                  {dup.cross_employee ? " · another employee" : ""}
                </p>
              ))}
            </div>
          ) : null}

          {/* Core editable fields */}
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="intake-category" label="Category">
                <Select
                  value={draft?.category ?? ""}
                  disabled={!draft || isBusy}
                  onValueChange={(next) => commitPatch({ category: next })}
                >
                  <SelectTrigger id="intake-category">
                    <SelectValue placeholder="Choose category" />
                  </SelectTrigger>
                  <SelectContent>
                    {categoryOptions.map((cat) => (
                      <SelectItem key={cat.value} value={cat.value}>
                        {cat.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              <Field id="intake-currency" label="Currency">
                <Select
                  value={draft?.currency ?? "INR"}
                  disabled={!draft || isBusy}
                  onValueChange={(next) => commitPatch({ currency: next })}
                >
                  <SelectTrigger id="intake-currency">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CURRENCIES.map((ccy) => (
                      <SelectItem key={ccy} value={ccy}>
                        {ccy}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <Field
                id="intake-total"
                label={`Total amount${sourceBadgeLabel(draft?.field_provenance_json.total_amount?.source) ? ` [${sourceBadgeLabel(draft?.field_provenance_json.total_amount?.source)}]` : ""}`}
              >
                <Input
                  id="intake-total"
                  type="number"
                  step="0.01"
                  min="0"
                  disabled={!draft || isBusy}
                  className="font-mono tabular-nums"
                  value={coreDraftValue("total_amount", draft?.total_amount)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, total_amount: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("total_amount")}
                />
              </Field>
              <Field
                id="intake-date"
                label={`Invoice date${sourceBadgeLabel(draft?.field_provenance_json.invoice_date?.source) ? ` [${sourceBadgeLabel(draft?.field_provenance_json.invoice_date?.source)}]` : ""}`}
              >
                <Input
                  id="intake-date"
                  type="date"
                  disabled={!draft || isBusy}
                  value={coreDraftValue("invoice_date", draft?.invoice_date)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, invoice_date: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("invoice_date")}
                />
              </Field>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <Field
                id="intake-vendor"
                label={`Vendor${sourceBadgeLabel(draft?.field_provenance_json.vendor_name?.source) ? ` [${sourceBadgeLabel(draft?.field_provenance_json.vendor_name?.source)}]` : ""}`}
              >
                <Input
                  id="intake-vendor"
                  disabled={!draft || isBusy}
                  value={coreDraftValue("vendor_name", draft?.vendor_name)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, vendor_name: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("vendor_name")}
                />
              </Field>
              <Field id="intake-invnum" label="Invoice #">
                <Input
                  id="intake-invnum"
                  disabled={!draft || isBusy}
                  className="font-mono"
                  value={coreDraftValue("invoice_number", draft?.invoice_number)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, invoice_number: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("invoice_number")}
                />
              </Field>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="intake-cc" label="Cost center">
                <Input
                  id="intake-cc"
                  disabled={!draft || isBusy}
                  className="font-mono"
                  value={coreDraftValue("cost_center_code", draft?.cost_center_code)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, cost_center_code: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("cost_center_code")}
                />
              </Field>
              {draft?.contract?.tax_regime === "india_gst" || draft?.currency === "INR" ? (
                <Field id="intake-gstin" label="Vendor GSTIN">
                  <Input
                    id="intake-gstin"
                    disabled={!draft || isBusy}
                    className="font-mono"
                    value={coreDraftValue("vendor_gstin", draft?.vendor_gstin)}
                    onChange={(e) =>
                      setSummaryEdits((prev) => ({ ...prev, vendor_gstin: e.target.value }))
                    }
                    onBlur={() => commitCoreEdit("vendor_gstin")}
                  />
                </Field>
              ) : null}
            </div>

            <Field id="intake-desc" label="Business purpose / note">
              <Textarea
                id="intake-desc"
                rows={2}
                disabled={!draft || isBusy}
                value={coreDraftValue("description", draft?.description)}
                onChange={(e) =>
                  setSummaryEdits((prev) => ({ ...prev, description: e.target.value }))
                }
                onBlur={() => commitCoreEdit("description")}
              />
            </Field>
          </div>

          {/* Dynamic org-configured fields */}
          {draft?.contract && draft.contract.fields.length > 0 ? (
            <>
              <Hairline />
              <div className="space-y-3">
                <p className="font-mono text-meta uppercase text-ink-2">Organization fields</p>
                {draft.contract.fields.map((rf) => (
                  <DynamicFieldWidget
                    key={`summary-meta-${rf.field_key}`}
                    fieldKey={rf.field_key}
                    label={rf.label}
                    description={rf.description}
                    fieldType={rf.field_type}
                    widgetHint={rf.widget_hint}
                    required={rf.required}
                    options={rf.options}
                    value={draft.metadata_json[rf.field_key]}
                    sourceExcerpt={rf.source_excerpt}
                    disabled={isBusy}
                    onChange={(nextVal) =>
                      commitPatch({ metadata_json: { [rf.field_key]: nextVal } })
                    }
                  />
                ))}
              </div>
            </>
          ) : null}

          {/* Declarations */}
          {draft?.contract && draft.contract.declarations.length > 0 ? (
            <>
              <Hairline />
              <div className="space-y-2.5">
                <p className="font-mono text-meta uppercase text-ink-2">Declarations</p>
                {draft.contract.declarations.map((decl) => (
                  <DynamicFieldWidget
                    key={`summary-decl-${decl.field_key}`}
                    fieldKey={decl.field_key}
                    label={decl.label}
                    description={decl.description}
                    fieldType="boolean"
                    widgetHint="checkbox"
                    required={decl.required}
                    value={Boolean(draft.declarations_json[decl.field_key])}
                    sourceExcerpt={decl.source_excerpt}
                    disabled={isBusy}
                    onChange={(nextVal) =>
                      commitPatch({ declarations_json: { [decl.field_key]: Boolean(nextVal) } })
                    }
                  />
                ))}
              </div>
            </>
          ) : null}

          {/* Required attachments */}
          {draft?.contract && draft.contract.required_attachments.length > 0 ? (
            <>
              <Hairline />
              <div className="space-y-2.5">
                <p className="font-mono text-meta uppercase text-ink-2">Required documents</p>
                {draft.contract.required_attachments.map((att) => (
                  <DynamicFieldWidget
                    key={`summary-att-${att.field_key}`}
                    fieldKey={att.field_key}
                    label={att.label}
                    description={
                      att.missing ? att.description : "Attached ✓ (upload another to replace/add)"
                    }
                    fieldType="file"
                    widgetHint="file_dropzone"
                    required={att.required}
                    value={att.value}
                    sourceExcerpt={att.source_excerpt}
                    disabled={isBusy}
                    onChange={() => {}}
                    onFileUpload={(file) => {
                      if (draft) {
                        uploadMutation.mutate({
                          id: draft.id,
                          file,
                          documentType: att.field_key.toLowerCase(),
                        });
                      }
                    }}
                  />
                ))}
              </div>
            </>
          ) : null}

          {/* Uploaded files */}
          {(draft?.documents ?? []).length > 0 ? (
            <>
              <Hairline />
              <div className="space-y-2">
                <p className="font-mono text-meta uppercase text-ink-2">
                  Attached files ({draft?.documents.length})
                </p>
                <ul className="space-y-2">
                  {(draft?.documents ?? []).map((doc) => (
                    <li
                      key={doc.id}
                      className="flex items-center justify-between gap-2 border border-line px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-body text-ink">
                          {sanitizeFilename(doc.filename)}
                        </p>
                        <p className="font-mono text-meta text-ink-2">
                          {doc.document_type} · {doc.ocr_engine ?? "ocr"}{" "}
                          {doc.ocr_confidence !== null
                            ? `(${Math.round(doc.ocr_confidence * 100)}%)`
                            : ""}
                          {doc.document_status && doc.document_status !== "original"
                            ? ` · ⚠ ${doc.document_status.toUpperCase()}`
                            : ""}
                        </p>
                      </div>
                      <button
                        type="button"
                        disabled={isBusy}
                        aria-label={`Remove ${sanitizeFilename(doc.filename)}`}
                        onClick={() =>
                          draft && deleteDocMutation.mutate({ id: draft.id, docId: doc.id })
                        }
                        className="inline-flex min-h-8 min-w-8 items-center justify-center font-mono text-body text-ink-2 hover:text-ink"
                      >
                        ×
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          ) : null}

          {/* Pre-flight policy rules & approval chain */}
          {draft?.contract &&
          (draft.contract.applicable_rules.length > 0 ||
            draft.contract.approval_chain.length > 0) ? (
            <>
              <Hairline />
              <div className="space-y-2">
                <p className="font-mono text-meta uppercase text-ink-2">
                  Policy & approval preview
                </p>
                {draft.contract.applicable_rules.map((rule) => (
                  <p key={rule.id} className="font-mono text-meta text-ink-2">
                    <span className="text-ink">{rule.rule_code}</span>:{" "}
                    {rule.converted_max_amount
                      ? `cap ${rule.converted_max_amount} ${draft.currency}${rule.per_unit ? ` (${rule.per_unit})` : ""}`
                      : rule.name}
                  </p>
                ))}
                {draft.contract.approval_chain.map((ap) => (
                  <p key={ap.policy_code} className="font-mono text-meta text-ink-2">
                    Approval ({ap.policy_code}):{" "}
                    {ap.steps.map((s) => `${s.approver_type}:${s.target}`).join(" → ")}
                  </p>
                ))}
              </div>
            </>
          ) : null}

          <Hairline />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <Button
              type="button"
              variant="text"
              size="compact"
              disabled={!draft || isBusy}
              onClick={() => draft && discardMutation.mutate(draft.id)}
            >
              Discard draft
            </Button>
            <Button
              type="button"
              disabled={
                !draft ||
                isBusy ||
                !draft.category ||
                !draft.total_amount ||
                Number(draft.total_amount) <= 0 ||
                (unresolvedDiscrepancies.length > 0 && !ackDiscrepancies) ||
                Boolean(draft.contract && !draft.contract.ready_to_submit)
              }
              onClick={() => draft && submitMutation.mutate(draft.id)}
            >
              {submitMutation.isPending ? "Submitting..." : "Confirm & Submit"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
