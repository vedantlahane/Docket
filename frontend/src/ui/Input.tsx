import type * as React from "react";
import { cn } from "@/lib/cn";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  hasError?: boolean;
}

export function Input({ className, type = "text", hasError = false, ...props }: InputProps) {
  return (
    <input
      type={type}
      aria-invalid={hasError || undefined}
      className={cn(
        "flex min-h-11 w-full rounded-input border bg-paper px-3 py-2 text-body text-ink",
        "placeholder:text-ink-2 transition-colors duration-150 ease-out",
        "focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
        "disabled:cursor-not-allowed disabled:bg-paper-2 disabled:text-ink-3",
        hasError ? "border-ink" : "border-line hover:border-ink-2",
        className,
      )}
      {...props}
    />
  );
}
