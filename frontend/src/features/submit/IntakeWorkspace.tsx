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
import { EXPENSE_CATEGORIES } from "@/features/submit/useSubmit";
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
import { SafeMarkdown } from "@/ui/SafeMarkdown";

export interface IntakeWorkspaceProps {
  initialDraftId?: string;
  onDraftChange?: (draftId: string | undefined) => void;
  onSubmitted: (claimId: string) => void;
}

const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "JPY", "AUD"] as const;

const FIELD_LABELS: Record<string, string> = {
  category: "category",
  total_amount: "amount",
  invoice_date: "date",
  vendor_name: "vendor",
  invoice_number: "invoice #",
  cost_center_code: "cost center",
  vendor_gstin: "GSTIN",
  description: "business purpose",
};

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

export function IntakeWorkspace({
  initialDraftId,
  onDraftChange,
  onSubmitted,
}: IntakeWorkspaceProps) {
  const queryClient = useQueryClient();
  const [activeDraftId, setActiveDraftId] = useState<string | null>(initialDraftId ?? null);
  const [draft, setDraft] = useState<ClaimDraftDto | null>(null);
  const [messageInput, setMessageInput] = useState("");
  const [ackDiscrepancies, setAckDiscrepancies] = useState(false);
  const [showDraftsDrawer, setShowDraftsDrawer] = useState(false);
  const [showMoreDetails, setShowMoreDetails] = useState(false);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [editingKey, setEditingKey] = useState<string | null>(null);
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
      onDraftChange?.(created.id);
      setDraft(created);
      setSummaryEdits({});
      setEditingKey(null);
      setAckDiscrepancies(false);
      setShowMoreDetails(false);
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
      onDraftChange?.(loaded.id);
      setDraft(loaded);
      setSummaryEdits({});
      setEditingKey(null);
      setAckDiscrepancies(false);
      setShowDraftsDrawer(false);
    },
  });

  // Start or load the initial draft once on mount using stable ref guard.
  const initializedRef = useRef(false);
  const createMutateRef = useRef(createDraftMutation.mutate);
  const loadMutateRef = useRef(loadDraftMutation.mutate);
  createMutateRef.current = createDraftMutation.mutate;
  loadMutateRef.current = loadDraftMutation.mutate;

  useEffect(() => {
    if (initializedRef.current) return;
    initializedRef.current = true;
    if (initialDraftId) {
      loadMutateRef.current(initialDraftId);
    } else {
      createMutateRef.current();
    }
  }, [initialDraftId]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [draft?.messages.length]);

  const patchMutation = useMutation({
    mutationFn: ({ id, body }: { id: string; body: DraftPatchBody }) =>
      intakeApi.patchDraft(id, body),
    onSuccess: (updated) => {
      setDraft(updated);
      setEditingKey(null);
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
      toast.success("Receipt scanned and added.");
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
      toast.success(`Submitted ${res.claim_number}. Starting audit.`);
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["intake", "drafts"] });
      onDraftChange?.(undefined);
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

  const handleDropFile = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDraggingFile(false);
    const file = e.dataTransfer.files?.[0];
    if (file && draft && !isBusy) {
      uploadMutation.mutate({ id: draft.id, file, documentType: "invoice" });
    }
  };

  const coreDraftValue = (fieldKey: string, fallback: string | null | undefined) =>
    summaryEdits[fieldKey] !== undefined ? summaryEdits[fieldKey] : (fallback ?? "");

  const commitCoreEdit = (fieldKey: string) => {
    if (!draft) return;
    if (summaryEdits[fieldKey] === undefined) {
      setEditingKey(null);
      return;
    }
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

  const categoryOptions =
    categoriesQuery.data && categoriesQuery.data.length > 0
      ? categoriesQuery.data.map((cat) => ({ value: cat.code, label: cat.label }))
      : EXPENSE_CATEGORIES;

  const categoryLabelByCode = new Map(categoryOptions.map((c) => [c.value, c.label]));
  const latestAssistantMsgId = [...(draft?.messages ?? [])]
    .reverse()
    .find((m) => m.role === "assistant")?.id;

  const unresolvedDiscrepancies = (draft?.discrepancies_json ?? []).filter((d) => !d.resolved);
  const savedDrafts = (draftsListQuery.data ?? []).filter(
    (d) => d.id !== activeDraftId || d.category || d.total_amount,
  );
  const otherDraftCount = savedDrafts.filter((d) => d.id !== activeDraftId).length;

  // Deduplicate missing requirement labels for calm, accurate plain-English status text.
  const missingSet = new Set<string>([
    ...(draft?.core_missing_keys ?? []),
    ...(draft?.contract?.missing_required_keys ?? []),
  ]);
  const missingNames = [...missingSet].map((key) => FIELD_LABELS[key] ?? key.replaceAll("_", " "));
  const canSubmitNow = Boolean(
    draft &&
      !isBusy &&
      draft.category &&
      draft.total_amount &&
      Number(draft.total_amount) > 0 &&
      (unresolvedDiscrepancies.length === 0 || ackDiscrepancies) &&
      (!draft.contract || draft.contract.ready_to_submit),
  );

  const hasOptionalValue = Boolean(
    draft?.vendor_name ||
      draft?.invoice_number ||
      draft?.cost_center_code ||
      draft?.vendor_gstin ||
      draft?.description,
  );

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
    <div className="grid items-start gap-10 lg:grid-cols-[minmax(0,1fr)_380px]">
      {/* Left: Calm editorial conversation pane */}
      <section
        aria-label="Guided expense intake"
        className={`flex min-w-0 flex-col transition-colors ${
          isDraggingFile
            ? "bg-paper-2/70 outline-2 outline-dashed outline-ink outline-offset-4"
            : ""
        }`}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDraggingFile(true);
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setIsDraggingFile(false);
          }
        }}
        onDrop={handleDropFile}
      >
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4">
          <div className="flex items-center gap-3">
            <Dot
              tone={draft?.can_submit ? "low" : "medium"}
              state={isBusy ? "pulse" : "solid"}
              label="Guided assistant"
              className="font-mono text-meta"
            />
            {draft?.config_version ? (
              <span className="font-mono text-meta text-ink-3">v{draft.config_version}</span>
            ) : null}
          </div>
          <div className="flex items-center gap-3">
            {otherDraftCount > 0 ? (
              <button
                type="button"
                onClick={() => setShowDraftsDrawer((prev) => !prev)}
                className="cursor-pointer font-mono text-meta text-ink-2 underline-offset-4 hover:text-ink hover:underline"
              >
                Saved drafts ({otherDraftCount})
              </button>
            ) : null}
            <Button
              type="button"
              variant="text"
              size="compact"
              disabled={isBusy}
              onClick={() => createDraftMutation.mutate()}
            >
              + New draft
            </Button>
          </div>
        </div>

        {showDraftsDrawer && savedDrafts.length > 0 ? (
          <div className="mb-4 flex flex-wrap gap-2 border-y border-line py-3">
            {savedDrafts.slice(0, 8).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => loadDraftMutation.mutate(item.id)}
                className={`min-h-8 cursor-pointer border px-2.5 font-mono text-meta transition-colors ${
                  item.id === activeDraftId
                    ? "border-ink bg-ink text-paper"
                    : "border-line bg-paper text-ink-2 hover:border-ink hover:text-ink"
                }`}
              >
                {item.category ? (categoryLabelByCode.get(item.category) ?? item.category) : "New"}{" "}
                ·{" "}
                {item.total_amount
                  ? formatAmount(Number(item.total_amount), item.currency)
                  : "draft"}
              </button>
            ))}
          </div>
        ) : null}

        <div className="min-h-80 space-y-6 pb-6">
          {(draft?.messages ?? []).map((msg) => {
            const isUser = msg.role === "user";
            const showWidgets =
              !isUser && msg.id === latestAssistantMsgId && msg.widgets_json.length > 0;

            return (
              <div key={msg.id} className={isUser ? "flex justify-end" : "space-y-4"}>
                {isUser ? (
                  <div className="max-w-[82%] border border-ink bg-ink px-4 py-2.5 text-body text-paper">
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  </div>
                ) : (
                  <div className="space-y-2 border-l-2 border-line pl-4">
                    <SafeMarkdown
                      content={msg.content}
                      className="max-w-[62ch] [&_p]:leading-relaxed"
                    />
                    {msg.citations_json.length > 0 ? (
                      <ul className="space-y-1 pt-1">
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
                )}

                {showWidgets ? (
                  <div className="space-y-3 pl-4">
                    {msg.widgets_json.map((widget) => {
                      const effectiveOptions =
                        widget.field_key === "category" &&
                        (!widget.options || widget.options.length === 0)
                          ? categoryOptions
                          : widget.options;
                      return (
                        <DynamicFieldWidget
                          key={`${msg.id}-${widget.widget_id}`}
                          fieldKey={widget.field_key}
                          label={widget.label}
                          description={widget.description}
                          fieldType={widget.field_type}
                          widgetHint={widget.widget_hint}
                          required={widget.required}
                          options={effectiveOptions}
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
                          onConfirm={
                            widget.widget_hint === "confirmation_card"
                              ? undefined
                              : () => {
                                  if (draft) submitMutation.mutate(draft.id);
                                }
                          }
                        />
                      );
                    })}
                  </div>
                ) : null}
              </div>
            );
          })}
          {!draft && createDraftMutation.isPending ? (
            <p className="font-mono text-meta text-ink-3">Starting draft…</p>
          ) : null}
          <div ref={chatEndRef} />
        </div>

        {/* Sticky composer bar */}
        <form
          onSubmit={handleSendMessage}
          className="sticky bottom-6 space-y-2 border border-line bg-paper p-2.5"
        >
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
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="compact"
              disabled={!draft || isBusy}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadMutation.isPending ? "Scanning…" : "Attach receipt"}
            </Button>
            <Input
              value={messageInput}
              disabled={!draft || messageMutation.isPending}
              onChange={(e) => setMessageInput(e.target.value)}
              placeholder='Describe your expense (e.g. "Hotel ₹8,500 yesterday") or ask policy…'
              className="min-w-44 flex-1 border-transparent bg-transparent focus-visible:border-line"
            />
            <Button
              type="submit"
              size="compact"
              disabled={!draft || !messageInput.trim() || isBusy}
            >
              Send
            </Button>
          </div>
          <p className="px-1 font-mono text-meta text-ink-3">
            Drop a PDF, JPG, or PNG anywhere on the left to auto-fill details.
          </p>
        </form>
      </section>

      {/* Right: Calm editorial receipt summary (progressive disclosure) */}
      <aside className="min-w-0 space-y-6 border border-line bg-paper-2/35 p-6 lg:sticky lg:top-20">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <p className="font-mono text-meta uppercase text-ink-2">
              {draft?.category
                ? (draft.contract?.category_label ??
                  categoryLabelByCode.get(draft.category) ??
                  draft.category)
                : "New claim"}
            </p>
            <p className="font-mono text-3xl font-normal tracking-tight tabular-nums text-ink">
              {draft?.total_amount
                ? formatAmount(Number(draft.total_amount), draft.currency)
                : formatAmount(0, draft?.currency ?? "INR")}
            </p>
          </div>
          <span
            className={`shrink-0 border px-2 py-0.5 font-mono text-meta ${
              canSubmitNow ? "border-ink bg-ink text-paper" : "border-line bg-paper text-ink-2"
            }`}
          >
            {canSubmitNow ? "Ready" : "Draft"}
          </span>
        </div>

        {unresolvedDiscrepancies.length > 0 ? (
          <div className="space-y-3 border border-ink bg-highlighter/70 p-3.5">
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
              Acknowledge conflicts if submitting anyway
            </label>
          </div>
        ) : null}

        {(draft?.duplicate_warnings_json ?? []).length > 0 ? (
          <div className="space-y-1 border-l-2 border-risk-high bg-paper p-3">
            <p className="font-mono text-meta font-semibold uppercase text-risk-high">
              Possible duplicate
            </p>
            {(draft?.duplicate_warnings_json ?? []).map((dup) => (
              <p key={dup.matched_claim_id} className="font-mono text-meta text-ink-2">
                Matches {dup.matched_claim_number} ({dup.match_type},{" "}
                {Math.round(dup.similarity_score * 100)}%)
              </p>
            ))}
          </div>
        ) : null}

        {/* Essential summary ledger (click any row to edit) */}
        <div className="divide-y divide-line border-y border-line">
          {/* Category row */}
          <SummaryEditRow
            label="Category"
            value={
              draft?.category
                ? (categoryLabelByCode.get(draft.category) ?? draft.category)
                : "Not selected"
            }
            isEmpty={!draft?.category}
            badge={sourceBadgeLabel(draft?.field_provenance_json.category?.source)}
            isEditing={editingKey === "category"}
            onEdit={() => setEditingKey(editingKey === "category" ? null : "category")}
            editor={
              <Select
                value={draft?.category ?? undefined}
                disabled={!draft || isBusy}
                onValueChange={(next) => commitPatch({ category: next })}
              >
                <SelectTrigger aria-label="Category">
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
            }
          />

          {/* Amount + Currency row */}
          <SummaryEditRow
            label="Amount"
            value={
              draft?.total_amount
                ? formatAmount(Number(draft.total_amount), draft.currency)
                : "Not provided"
            }
            isEmpty={!draft?.total_amount}
            mono
            badge={sourceBadgeLabel(draft?.field_provenance_json.total_amount?.source)}
            isEditing={editingKey === "total_amount"}
            onEdit={() => setEditingKey(editingKey === "total_amount" ? null : "total_amount")}
            editor={
              <div className="flex gap-2">
                <Select
                  value={draft?.currency ?? "INR"}
                  disabled={!draft || isBusy}
                  onValueChange={(next) => commitPatch({ currency: next })}
                >
                  <SelectTrigger className="w-24 shrink-0" aria-label="Currency">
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
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  aria-label="Total amount"
                  disabled={!draft || isBusy}
                  className="min-w-0 flex-1 font-mono tabular-nums"
                  value={coreDraftValue("total_amount", draft?.total_amount)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, total_amount: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("total_amount")}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      commitCoreEdit("total_amount");
                    }
                  }}
                />
              </div>
            }
          />

          {/* Invoice Date row */}
          <SummaryEditRow
            label="Date"
            value={draft?.invoice_date ?? "Not provided"}
            isEmpty={!draft?.invoice_date}
            mono
            badge={sourceBadgeLabel(draft?.field_provenance_json.invoice_date?.source)}
            isEditing={editingKey === "invoice_date"}
            onEdit={() => setEditingKey(editingKey === "invoice_date" ? null : "invoice_date")}
            editor={
              <Input
                type="date"
                aria-label="Invoice date"
                disabled={!draft || isBusy}
                value={coreDraftValue("invoice_date", draft?.invoice_date)}
                onChange={(e) => {
                  const nextVal = e.target.value;
                  setSummaryEdits((prev) => ({ ...prev, invoice_date: nextVal }));
                  if (nextVal) {
                    commitPatch({ invoice_date: nextVal });
                  }
                }}
              />
            }
          />

          {/* Populated optional rows shown automatically */}
          {draft?.vendor_name ? (
            <SummaryEditRow
              label="Vendor"
              value={draft.vendor_name}
              badge={sourceBadgeLabel(draft.field_provenance_json.vendor_name?.source)}
              isEditing={editingKey === "vendor_name"}
              onEdit={() => setEditingKey(editingKey === "vendor_name" ? null : "vendor_name")}
              editor={
                <Input
                  aria-label="Vendor"
                  disabled={isBusy}
                  value={coreDraftValue("vendor_name", draft.vendor_name)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, vendor_name: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("vendor_name")}
                />
              }
            />
          ) : null}

          {draft?.invoice_number ? (
            <SummaryEditRow
              label="Invoice #"
              value={draft.invoice_number}
              mono
              isEditing={editingKey === "invoice_number"}
              onEdit={() =>
                setEditingKey(editingKey === "invoice_number" ? null : "invoice_number")
              }
              editor={
                <Input
                  aria-label="Invoice number"
                  disabled={isBusy}
                  className="font-mono"
                  value={coreDraftValue("invoice_number", draft.invoice_number)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, invoice_number: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("invoice_number")}
                />
              }
            />
          ) : null}

          {draft?.cost_center_code ? (
            <SummaryEditRow
              label="Cost center"
              value={draft.cost_center_code}
              mono
              isEditing={editingKey === "cost_center_code"}
              onEdit={() =>
                setEditingKey(editingKey === "cost_center_code" ? null : "cost_center_code")
              }
              editor={
                <Input
                  aria-label="Cost center"
                  disabled={isBusy}
                  className="font-mono"
                  value={coreDraftValue("cost_center_code", draft.cost_center_code)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, cost_center_code: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("cost_center_code")}
                />
              }
            />
          ) : null}

          {draft?.vendor_gstin ? (
            <SummaryEditRow
              label="Vendor GSTIN"
              value={draft.vendor_gstin}
              mono
              isEditing={editingKey === "vendor_gstin"}
              onEdit={() => setEditingKey(editingKey === "vendor_gstin" ? null : "vendor_gstin")}
              editor={
                <Input
                  aria-label="Vendor GSTIN"
                  disabled={isBusy}
                  className="font-mono"
                  value={coreDraftValue("vendor_gstin", draft.vendor_gstin)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, vendor_gstin: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("vendor_gstin")}
                />
              }
            />
          ) : null}

          {draft?.description ? (
            <SummaryEditRow
              label="Purpose"
              value={draft.description}
              isEditing={editingKey === "description"}
              onEdit={() => setEditingKey(editingKey === "description" ? null : "description")}
              editor={
                <Textarea
                  aria-label="Business purpose"
                  rows={2}
                  disabled={isBusy}
                  value={coreDraftValue("description", draft.description)}
                  onChange={(e) =>
                    setSummaryEdits((prev) => ({ ...prev, description: e.target.value }))
                  }
                  onBlur={() => commitCoreEdit("description")}
                />
              }
            />
          ) : null}
        </div>

        {/* Progressive disclosure for optional details */}
        <div>
          <button
            type="button"
            onClick={() => setShowMoreDetails((prev) => !prev)}
            className="cursor-pointer font-mono text-meta text-ink-2 underline-offset-4 hover:text-ink hover:underline"
          >
            {showMoreDetails
              ? "Hide optional details"
              : hasOptionalValue
                ? "Edit optional details"
                : "+ Add vendor, invoice #, or note"}
          </button>

          {showMoreDetails ? (
            <div className="mt-4 space-y-3">
              <Field id="intake-vendor" label="Vendor">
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
              <Field id="intake-desc" label="Business purpose">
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
          ) : null}
        </div>

        {/* Dynamic org-configured fields */}
        {draft?.contract && draft.contract.fields.length > 0 ? (
          <>
            <Hairline />
            <div className="space-y-3">
              <p className="font-mono text-meta uppercase text-ink-2">Required details</p>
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
                  description={att.missing ? att.description : "Attached"}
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

        {/* Attached files */}
        {(draft?.documents ?? []).length > 0 ? (
          <>
            <Hairline />
            <div className="space-y-2">
              <p className="font-mono text-meta uppercase text-ink-2">
                Files ({draft?.documents.length})
              </p>
              <ul className="space-y-2">
                {(draft?.documents ?? []).map((doc) => (
                  <li
                    key={doc.id}
                    className="flex items-center justify-between gap-2 border border-line bg-paper px-3 py-2"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-body text-ink">
                        {sanitizeFilename(doc.filename)}
                      </p>
                      <p className="font-mono text-meta text-ink-2">
                        {doc.document_type}
                        {doc.ocr_confidence !== null
                          ? ` · ${Math.round(doc.ocr_confidence * 100)}% OCR`
                          : ""}
                        {doc.document_status && doc.document_status !== "original"
                          ? ` · ${doc.document_status.toUpperCase()}`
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
                      className="inline-flex min-h-8 min-w-8 shrink-0 cursor-pointer items-center justify-center font-mono text-body text-ink-2 hover:text-ink"
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </>
        ) : null}

        {/* Pre-flight policy rules & approval preview */}
        {draft?.contract &&
        (draft.contract.applicable_rules.length > 0 || draft.contract.approval_chain.length > 0) ? (
          <>
            <Hairline />
            <div className="space-y-1.5">
              <p className="font-mono text-meta uppercase text-ink-2">Policy preview</p>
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
                  Approvers: {ap.steps.map((s) => s.target).join(" → ")}
                </p>
              ))}
            </div>
          </>
        ) : null}

        {/* Primary submit action */}
        <div className="space-y-2.5 pt-2">
          <Button
            type="button"
            className="w-full"
            disabled={!canSubmitNow}
            onClick={() => draft && submitMutation.mutate(draft.id)}
          >
            {submitMutation.isPending ? "Submitting…" : "Confirm & Submit"}
          </Button>
          {!canSubmitNow && draft ? (
            <p className="font-mono text-meta text-ink-3">
              {unresolvedDiscrepancies.length > 0 && !ackDiscrepancies
                ? "Resolve the conflict above before submitting."
                : missingNames.length > 0
                  ? `Still needed: ${missingNames.slice(0, 4).join(", ")}${missingNames.length > 4 ? ` (+${missingNames.length - 4})` : ""}.`
                  : "Complete required details to submit."}
            </p>
          ) : null}
          <div className="flex justify-center pt-1">
            <Button
              type="button"
              variant="text"
              size="compact"
              disabled={!draft || isBusy}
              onClick={() => draft && discardMutation.mutate(draft.id)}
            >
              Discard draft
            </Button>
          </div>
        </div>
      </aside>
    </div>
  );
}

interface SummaryEditRowProps {
  label: string;
  value: string;
  isEmpty?: boolean;
  mono?: boolean;
  badge?: string | null;
  isEditing: boolean;
  onEdit: () => void;
  editor: React.ReactNode;
}

function SummaryEditRow({
  label,
  value,
  isEmpty,
  mono,
  badge,
  isEditing,
  onEdit,
  editor,
}: SummaryEditRowProps) {
  return (
    <div className="py-2.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className="shrink-0 font-mono text-meta text-ink-2">{label}</span>
        <div className="flex min-w-0 items-baseline gap-2">
          {badge ? <span className="shrink-0 font-mono text-meta text-ink-3">{badge}</span> : null}
          <button
            type="button"
            onClick={onEdit}
            className={`cursor-pointer truncate text-right text-body transition-colors hover:underline underline-offset-4 ${
              mono ? "font-mono tabular-nums" : ""
            } ${isEmpty ? "text-ink-3" : "text-ink"}`}
          >
            {isEditing ? "Close" : value}
          </button>
        </div>
      </div>
      {isEditing ? <div className="mt-2.5">{editor}</div> : null}
    </div>
  );
}
