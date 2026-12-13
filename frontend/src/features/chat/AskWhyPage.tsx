import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import { useAskWhyMutation, useClaimChatMessagesQuery } from "@/features/chat/useAskWhy";
import { ClaimSubnav } from "@/features/claim/ClaimSubnav";
import { useClaimDetailQuery } from "@/features/claim/useClaim";
import { formatTimestamp } from "@/lib/format";
import {
  Button,
  Empty,
  ErrorState,
  Field,
  Hairline,
  PageTitle,
  Skeleton,
  Textarea,
  TextLink,
  useDelayedLoading,
} from "@/ui";
import { SafeMarkdown } from "@/ui/SafeMarkdown";

export interface AskWhyPageProps {
  claimId: string;
}

const SUGGESTED_QUESTION = "Why was this flagged?";
const QUICK_QUESTIONS = [
  SUGGESTED_QUESTION,
  "Which policy version applies?",
  "Break down the numbers",
] as const;

export function AskWhyPage({ claimId }: AskWhyPageProps) {
  const inputId = useId();
  const [draft, setDraft] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [streamingReply, setStreamingReply] = useState("");
  const [expandedExcerpts, setExpandedExcerpts] = useState<Record<string, boolean>>({});
  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const claimQuery = useClaimDetailQuery(claimId);
  const messagesQuery = useClaimChatMessagesQuery(claimId);
  const askMutation = useAskWhyMutation(claimId);

  const showSkeleton = useDelayedLoading(messagesQuery.isLoading);
  const messages = messagesQuery.data ?? [];

  const submitQuestion = async (questionText: string) => {
    const trimmed = questionText.trim();
    if (!trimmed) {
      setFormError("Enter a question about this claim.");
      return;
    }
    setFormError(null);
    setDraft("");
    setPendingQuestion(trimmed);
    setStreamingReply("");

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      await askMutation.mutateAsync({
        question: trimmed,
        signal: controller.signal,
        onDelta: (partial) => {
          setStreamingReply(partial);
        },
      });
      setPendingQuestion(null);
      setStreamingReply("");
    } catch {
      setPendingQuestion(null);
      setStreamingReply("");
      if (!controller.signal.aborted) {
        setDraft(trimmed);
      }
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
    }
  };

  const toggleExcerpt = (key: string) => {
    setExpandedExcerpts((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await submitQuestion(draft);
  };

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>

      <PageTitle
        title="Why was this flagged?"
        subtitle={
          claimQuery.data
            ? `${claimQuery.data.vendorName ?? "Unknown vendor"} · ${claimQuery.data.claimNumber}`
            : undefined
        }
        isMock={isFeatureMocked("policy_chat")}
      />

      <ClaimSubnav
        claimId={claimId}
        active="ask"
        showFixFields={claimQuery.data?.status === "needs_manual_correction"}
      />

      {messagesQuery.isError ? (
        <ErrorState
          message="Could not load conversation history."
          cause={messagesQuery.error instanceof Error ? messagesQuery.error.message : undefined}
          requestId={
            messagesQuery.error instanceof DocketApiError
              ? messagesQuery.error.requestId
              : undefined
          }
          onRetry={() => void messagesQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-6">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : null}

      {!messagesQuery.isLoading && !messagesQuery.isError ? (
        <div className="space-y-8">
          {messages.length === 0 ? (
            <Empty
              message="No questions asked yet."
              detail="Start from the suggested question or ask about a specific policy rule or calculation."
            />
          ) : (
            <ol aria-label="Policy explanation conversation" className="border-t border-line">
              {messages.map((msg) => (
                <li key={msg.id} className="space-y-3 border-b border-line py-6">
                  <div className="flex items-baseline justify-between gap-4 font-mono text-meta text-ink-2">
                    <span>{msg.role === "user" ? "Question" : "Explanation"}</span>
                    <span>{formatTimestamp(msg.createdAt)}</span>
                  </div>

                  <SafeMarkdown content={msg.content} />

                  {msg.role === "assistant" && msg.citations.length > 0 ? (
                    <div className="space-y-3 pt-1">
                      <div className="flex flex-wrap gap-4">
                        {msg.citations.map((citation, idx) => {
                          const citationKey = `${msg.id}-${citation.policyId}-${idx}`;
                          const isExpanded = Boolean(expandedExcerpts[citationKey]);
                          return (
                            <div
                              key={citationKey}
                              className="inline-flex flex-wrap items-center gap-2"
                            >
                              <Link
                                to="/claims/$claimId/evidence"
                                params={{ claimId }}
                                search={{ anchor: `citation-${citation.policyId}` }}
                                className="font-mono text-meta text-ink-2 underline underline-offset-4 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                              >
                                {citation.document} · {citation.section} · p.{citation.page} →
                              </Link>
                              {citation.excerpt ? (
                                <Button
                                  type="button"
                                  variant="text"
                                  size="compact"
                                  aria-expanded={isExpanded}
                                  onClick={() => toggleExcerpt(citationKey)}
                                >
                                  {isExpanded ? "Hide excerpt" : "Excerpt"}
                                </Button>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>

                      {msg.citations.map((citation, idx) => {
                        const citationKey = `${msg.id}-${citation.policyId}-${idx}`;
                        if (!citation.excerpt || !expandedExcerpts[citationKey]) {
                          return null;
                        }
                        return (
                          <blockquote
                            key={`excerpt-${citationKey}`}
                            className="border-l-2 border-ink bg-paper-2 px-4 py-2 text-body text-ink"
                          >
                            <p className="mb-1 font-mono text-meta text-ink-2">
                              {citation.document} · {citation.section} · p.{citation.page}
                            </p>
                            <p>{citation.excerpt}</p>
                          </blockquote>
                        );
                      })}
                    </div>
                  ) : null}
                </li>
              ))}
            </ol>
          )}

          {askMutation.isPending ? (
            <div aria-live="polite" className="space-y-4 border-b border-line py-4">
              {pendingQuestion ? (
                <div className="space-y-1 border-b border-line pb-3">
                  <span className="font-mono text-meta text-ink-2">Question</span>
                  <p className="text-body text-ink">{pendingQuestion}</p>
                </div>
              ) : null}
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-meta text-ink-2">
                    {streamingReply ? "Explanation" : "Reading claim evidence..."}
                  </span>
                  <Button
                    type="button"
                    variant="text"
                    size="compact"
                    onClick={() => abortControllerRef.current?.abort()}
                  >
                    Stop
                  </Button>
                </div>
                {streamingReply ? <SafeMarkdown content={streamingReply} /> : null}
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap gap-3">
            {QUICK_QUESTIONS.map((q) => (
              <Button
                key={q}
                type="button"
                variant="outline"
                disabled={askMutation.isPending}
                onClick={() => void submitQuestion(q)}
              >
                {q}
              </Button>
            ))}
          </div>

          <Hairline />

          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <Field id={inputId} label="Ask about findings or policy" error={formError ?? undefined}>
              <Textarea
                id={inputId}
                rows={3}
                value={draft}
                placeholder={SUGGESTED_QUESTION}
                onChange={(e) => {
                  setFormError(null);
                  setDraft(e.target.value);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void submitQuestion(draft);
                  }
                }}
              />
            </Field>

            {askMutation.isError ? (
              <ErrorState
                message="Could not get a response."
                cause={askMutation.error instanceof Error ? askMutation.error.message : undefined}
                requestId={
                  askMutation.error instanceof DocketApiError
                    ? askMutation.error.requestId
                    : undefined
                }
              />
            ) : null}

            <div>
              <Button type="submit" disabled={askMutation.isPending}>
                {askMutation.isPending ? "Answering..." : "Send"}
              </Button>
            </div>
          </form>
        </div>
      ) : null}
    </section>
  );
}
