import type * as React from "react";
import { cn } from "@/lib/cn";
import { Skeleton } from "@/ui/Skeleton";

export interface FieldProps {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
  disabled?: boolean;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  children: React.ReactNode;
  className?: string;
}

export function Field({
  id,
  label,
  hint,
  error,
  required = false,
  disabled = false,
  loading = false,
  empty = false,
  emptyText = "Not provided",
  children,
  className,
}: FieldProps) {
  return (
    <div className={cn("space-y-2", className)}>
      <label
        htmlFor={id}
        className={cn("block text-body font-semibold", disabled ? "text-ink-3" : "text-ink")}
      >
        {label}
        {required ? (
          <span className="ml-1 font-mono text-meta font-normal text-ink-2">*</span>
        ) : null}
      </label>
      {loading ? (
        <Skeleton className="h-11 w-full" />
      ) : empty ? (
        <p className="min-h-11 border border-line bg-paper px-3 py-2 text-body text-ink-2">
          {emptyText}
        </p>
      ) : (
        children
      )}
      {error ? (
        <p role="alert" className="text-body text-ink">
          {error}
        </p>
      ) : hint ? (
        <p className="text-body text-ink-2">{hint}</p>
      ) : null}
    </div>
  );
}
