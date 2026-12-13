import type * as React from "react";
import { cn } from "@/lib/cn";
import { Skeleton } from "@/ui/Skeleton";

export interface RowProps extends React.HTMLAttributes<HTMLDivElement> {
  selected?: boolean;
  disabled?: boolean;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  interactive?: boolean;
}

export function Row({
  selected = false,
  disabled = false,
  loading = false,
  empty = false,
  emptyText = "No entry",
  interactive = false,
  className,
  children,
  ...props
}: RowProps) {
  if (loading) {
    return (
      <div className={cn("border-b border-line py-4", className)}>
        <Skeleton className="h-6 w-full" />
      </div>
    );
  }

  if (empty) {
    return (
      <div className={cn("border-b border-line py-4 text-body text-ink-2", className)}>
        {emptyText}
      </div>
    );
  }

  return (
    <div
      data-selected={selected ? "true" : undefined}
      data-disabled={disabled ? "true" : undefined}
      className={cn(
        "min-h-11 border-b border-line border-l-2 border-l-transparent py-3 px-2 transition-colors duration-150 ease-out",
        interactive && !disabled && "cursor-pointer hover:bg-paper-2/80",
        selected && "border-l-ink bg-paper-2",
        disabled && "pointer-events-none text-ink-3",
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}
