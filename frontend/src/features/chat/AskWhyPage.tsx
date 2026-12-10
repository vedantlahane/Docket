import { Link } from "@tanstack/react-router";
import { useId, useState } from "react";
import { DocketApiError } from "@/api/client";
import { isFeatureMocked } from "@/api/features";
import { useAskWhyMutation, useClaimChatMessagesQuery } from "@/features/chat/useAskWhy";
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

export function AskWhyPage({ claimId }: AskWhyPageProps) {
  const inputId = useId();
  const [draft, setDraft] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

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
    try {
      await askMutation.mutateAsync(trimmed);
    } catch {
      setDraft(trimmed);
    }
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
                    <div className="flex flex-wrap gap-4 pt-1">
                      {msg.citations.map((citation, idx) => (
                        <Link
                          key={`${citation.policyId}-${idx}`}
                          to="/claims/$claimId/evidence"
                          params={{ claimId }}
                          search={{ anchor: `citation-${citation.policyId}` }}
                          className="font-mono text-meta text-ink-2 underline underline-offset-4 hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2"
                        >
                          {citation.document} · {citation.section} · p.{citation.page} →
                        </Link>
                      ))}
                    </div>
                  ) : null}
                </li>
              ))}
            </ol>
          )}

          {!messages.some((msg) => msg.role === "user") ? (
            <div>
              <Button
                type="button"
                variant="outline"
                disabled={askMutation.isPending}
                onClick={() => void submitQuestion(SUGGESTED_QUESTION)}
              >
                {SUGGESTED_QUESTION}
              </Button>
            </div>
          ) : null}

          {askMutation.isPending ? (
            <div aria-live="polite" className="space-y-2 border-b border-line py-4">
              <p className="font-mono text-meta text-ink-2">Reading claim evidence...</p>
            </div>
          ) : null}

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
