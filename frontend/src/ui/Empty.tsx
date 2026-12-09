import type * as React from "react";
import { cn } from "@/lib/cn";

export interface EmptyProps {
  message: string;
  detail?: string;
  action?: React.ReactNode;
  className?: string;
}

export function Empty({ message, detail, action, className }: EmptyProps) {
  return (
    <div className={cn("border-t border-b border-line py-8 space-y-2", className)}>
      <p className="text-lead text-ink">{message}</p>
      {detail ? <p className="text-body text-ink-2">{detail}</p> : null}
      {action ? <div className="pt-2">{action}</div> : null}
    </div>
  );
}
