import type * as React from "react";
import { cn } from "@/lib/cn";

export interface KbdProps extends React.HTMLAttributes<HTMLElement> {}

export function Kbd({ className, children, ...props }: KbdProps) {
  return (
    <kbd
      className={cn(
        "inline-flex items-center justify-center rounded-input border border-line bg-paper-2 px-1.5 py-0.5 font-mono text-meta text-ink",
        className,
      )}
      {...props}
    >
      {children}
    </kbd>
  );
}
