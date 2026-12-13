import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { DocketApiError } from "@/api/client";
import type { Notification } from "@/api/schemas";
import {
  type ReplyUploadStageInfo,
  useInboxNotificationsQuery,
  useMarkNotificationReadMutation,
  useReplyClarificationMutation,
} from "@/features/inbox/useInbox";
import { formatTimestamp, sanitizeFilename } from "@/lib/format";
import {
  Button,
  Dot,
  type DotTone,
  Empty,
  ErrorState,
  Field,
  Input,
  MockMarker,
  PageTitle,
  Skeleton,
  Textarea,
  TextLink,
  useDelayedLoading,
} from "@/ui";

function notificationTone(item: Notification): DotTone {
  if (item.isRead) {
    return "neutral";
  }
  if (item.eventType.includes("clarification") || item.eventType.includes("manual")) {
    return "medium";
  }
  return "low";
}

function isClarificationItem(item: Notification): boolean {
  return Boolean(
    item.claimId && (item.eventType === "claim.clarification_requested" || Boolean(item.question)),
  );
}

function formatReplyStage(info: ReplyUploadStageInfo | null): string {
  if (!info) {
    return "Preparing reply...";
  }
  const countPrefix =
    info.total && info.total > 1 && info.index ? ` (${info.index}/${info.total})` : "";
  switch (info.phase) {
    case "uploading":
      return `Uploading attachment${countPrefix}${info.filename ? ` ${sanitizeFilename(info.filename)}` : ""}${info.percent !== undefined ? ` · ${info.percent}%` : ""}...`;
    case "uploaded":
      return `Uploaded ${info.filename ? sanitizeFilename(info.filename) : "attachment"}${countPrefix} · posting reply...`;
    case "posting":
      return info.total && info.total > 0
        ? "Attachments uploaded · posting reply..."
        : "Posting reply & updating claim...";
  }
}

export function InboxPage() {
  const notificationsQuery = useInboxNotificationsQuery();
  const markReadMutation = useMarkNotificationReadMutation();
  const replyMutation = useReplyClarificationMutation();

  const [activeReplyId, setActiveReplyId] = useState<string | null>(null);
  const [replyText, setReplyText] = useState("");
  const [replyFiles, setReplyFiles] = useState<File[]>([]);
  const [replyStageInfo, setReplyStageInfo] = useState<ReplyUploadStageInfo | null>(null);
  const [replyError, setReplyError] = useState<string | null>(null);
  const [repliedBanner, setRepliedBanner] = useState<string | null>(null);

  const showSkeleton = useDelayedLoading(notificationsQuery.isLoading);
  const notifications = notificationsQuery.data ?? [];

  const openReply = (item: Notification) => {
    setActiveReplyId(item.id);
    setReplyText("");
    setReplyFiles([]);
    setReplyStageInfo(null);
    setReplyError(null);
    setRepliedBanner(null);
  };

  const handleSubmitReply = async (event: React.FormEvent, item: Notification) => {
    event.preventDefault();
    setReplyError(null);
    const trimmed = replyText.trim();
    if (!trimmed) {
      setReplyError("Enter a reply for the reviewer.");
      return;
    }
    if (!item.claimId) {
      setReplyError("Associated claim ID is missing.");
      return;
    }

    setReplyStageInfo(null);
    try {
      await replyMutation.mutateAsync({
        claimId: item.claimId,
        notificationId: item.id,
        message: trimmed,
        files: replyFiles,
        onStageChange: setReplyStageInfo,
      });
      setActiveReplyId(null);
      setReplyText("");
      setReplyFiles([]);
      setRepliedBanner(`Reply sent for ${item.claimNumber ?? item.claimId}.`);
    } catch {
      // Inline ErrorState displays replyMutation.error
    } finally {
      setReplyStageInfo(null);
    }
  };

  return (
    <section className="space-y-12">
      <PageTitle
        title="What's changed?"
        subtitle="Claim status updates and reviewer clarification requests."
        mockFeature="notifications"
      />

      {repliedBanner ? (
        <p role="status" className="border-t border-b border-line py-3 text-body text-ink">
          {repliedBanner}
        </p>
      ) : null}

      {notificationsQuery.isError ? (
        <ErrorState
          message="Could not load inbox notifications."
          cause={
            notificationsQuery.error instanceof Error ? notificationsQuery.error.message : undefined
          }
          requestId={
            notificationsQuery.error instanceof DocketApiError
              ? notificationsQuery.error.requestId
              : undefined
          }
          onRetry={() => void notificationsQuery.refetch()}
        />
      ) : null}

      {showSkeleton ? (
        <div className="space-y-4 border-t border-line pt-4">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : null}

      {!notificationsQuery.isLoading && !notificationsQuery.isError ? (
        notifications.length === 0 ? (
          <Empty
            message="Inbox is clear."
            detail="Status changes and clarification requests will appear here."
          />
        ) : (
          <ul aria-label="Notifications" className="border-t border-line">
            {notifications.map((item) => {
              const isClarification = isClarificationItem(item);
              const isReplying = activeReplyId === item.id;
              const replyInputId = `inbox-reply-${item.id}`;
              const filesInputId = `inbox-files-${item.id}`;

              return (
                <li key={item.id} className="space-y-4 border-b border-line py-5">
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="min-w-0 space-y-2">
                      <div className="flex flex-wrap items-center gap-3">
                        <Dot
                          tone={notificationTone(item)}
                          state={item.isRead ? "empty" : "solid"}
                          label={item.isRead ? "Read" : "Unread"}
                          className="font-mono text-meta text-ink-2"
                        />
                        <span className="font-mono text-meta text-ink-2">
                          {formatTimestamp(item.createdAt)}
                        </span>
                      </div>

                      <p className="text-body font-semibold text-ink">{item.message}</p>

                      {item.question ? (
                        <blockquote className="border-l border-line pl-3 text-body text-ink-2">
                          {item.question}
                        </blockquote>
                      ) : null}
                    </div>

                    <div className="flex flex-wrap items-center gap-4">
                      {isClarification && !item.isRead && !isReplying ? (
                        <Button type="button" variant="primary" onClick={() => openReply(item)}>
                          Reply
                        </Button>
                      ) : null}

                      {item.eventType === "claim.needs_manual_correction" && item.claimId ? (
                        <TextLink asChild arrow="right">
                          <Link to="/claims/$claimId/fix-fields" params={{ claimId: item.claimId }}>
                            Fix fields
                          </Link>
                        </TextLink>
                      ) : item.claimId ? (
                        <TextLink asChild arrow="right">
                          <Link to="/claims/$claimId" params={{ claimId: item.claimId }}>
                            Open claim
                          </Link>
                        </TextLink>
                      ) : null}

                      {!item.isRead && !isClarification ? (
                        <Button
                          type="button"
                          variant="text"
                          disabled={markReadMutation.isPending}
                          onClick={() => markReadMutation.mutate(item.id)}
                        >
                          Mark read
                        </Button>
                      ) : null}
                    </div>
                  </div>

                  {isReplying ? (
                    <form
                      onSubmit={(event) => handleSubmitReply(event, item)}
                      noValidate
                      className="space-y-4 border-l border-line pl-4"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-meta text-ink-2">
                          Clarification response
                        </span>
                        <MockMarker feature="clarification_roundtrip" />
                      </div>

                      <Field id={replyInputId} label="Your reply" error={replyError ?? undefined}>
                        <Textarea
                          id={replyInputId}
                          rows={3}
                          value={replyText}
                          onChange={(e) => {
                            setReplyError(null);
                            setReplyText(e.target.value);
                          }}
                          placeholder="Provide attendee details or explain the exception."
                        />
                      </Field>

                      <Field
                        id={filesInputId}
                        label="Supporting files"
                        hint="Optional PDF, JPG, or PNG"
                      >
                        <Input
                          id={filesInputId}
                          type="file"
                          multiple
                          accept=".pdf,.jpg,.jpeg,.png"
                          onChange={(e) => setReplyFiles(Array.from(e.target.files ?? []))}
                        />
                      </Field>

                      {replyFiles.length > 0 ? (
                        <p className="font-mono text-meta text-ink-2">
                          Attached:{" "}
                          {replyFiles.map((file) => sanitizeFilename(file.name)).join(", ")}
                        </p>
                      ) : null}

                      {replyMutation.isError ? (
                        <ErrorState
                          message="Could not send clarification reply."
                          cause={
                            replyMutation.error instanceof Error
                              ? replyMutation.error.message
                              : undefined
                          }
                          requestId={
                            replyMutation.error instanceof DocketApiError
                              ? replyMutation.error.requestId
                              : undefined
                          }
                        />
                      ) : null}

                      {replyMutation.isPending ? (
                        <div
                          role="status"
                          aria-live="polite"
                          className="border border-line bg-paper-2 px-3 py-2"
                        >
                          <Dot
                            tone="medium"
                            state="pulse"
                            label={formatReplyStage(replyStageInfo)}
                            className="font-mono text-meta"
                          />
                        </div>
                      ) : null}

                      <div className="flex flex-wrap items-center gap-4">
                        <Button type="submit" disabled={replyMutation.isPending}>
                          {replyMutation.isPending
                            ? replyStageInfo?.phase === "uploading"
                              ? `Uploading (${replyStageInfo.percent ?? 0}%)...`
                              : "Posting reply..."
                            : "Send reply"}
                        </Button>
                        <Button
                          type="button"
                          variant="text"
                          disabled={replyMutation.isPending}
                          onClick={() => setActiveReplyId(null)}
                        >
                          Cancel
                        </Button>
                      </div>
                    </form>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )
      ) : null}
    </section>
  );
}
