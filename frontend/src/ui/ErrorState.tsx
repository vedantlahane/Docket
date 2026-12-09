import { cn } from "@/lib/cn";
import { Button } from "@/ui/Button";

export interface ErrorStateProps {
  message: string;
  cause?: string;
  requestId?: string;
  retryLabel?: string;
  onRetry?: () => void;
  className?: string;
}

export function ErrorState({
  message,
  cause,
  requestId,
  retryLabel = "Try again",
  onRetry,
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn("border-t border-b border-line py-8 space-y-4 bg-paper", className)}
    >
      <div className="space-y-1">
        <p className="text-lead text-ink">{message}</p>
        {cause ? <p className="text-body text-ink-2">{cause}</p> : null}
        {requestId ? (
          <p className="font-mono text-meta text-ink-2">request_id: {requestId}</p>
        ) : null}
      </div>
      {onRetry ? (
        <Button variant="outline" onClick={onRetry}>
          {retryLabel}
        </Button>
      ) : null}
    </div>
  );
}
