import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";
import { cn } from "@/lib/cn";

const buttonVariants = cva(
  [
    "inline-flex items-center justify-center gap-2 whitespace-nowrap font-normal text-body",
    "min-h-11 px-4 transition-opacity duration-150 ease-out cursor-pointer",
    "focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
    "disabled:pointer-events-none disabled:cursor-not-allowed",
  ].join(" "),
  {
    variants: {
      variant: {
        primary: [
          "bg-ink text-paper rounded-none border border-ink",
          "hover:opacity-90 active:opacity-80",
          "disabled:bg-paper-2 disabled:text-ink-3 disabled:border-line",
        ].join(" "),
        outline: [
          "bg-paper text-ink rounded-none border border-line",
          "hover:bg-paper-2 hover:border-ink-2 active:bg-paper-2",
          "disabled:text-ink-3 disabled:border-line disabled:bg-paper",
        ].join(" "),
        destructive: [
          "bg-paper text-ink rounded-none border border-risk-high",
          "hover:bg-risk-high hover:text-paper active:opacity-90",
          "disabled:text-ink-3 disabled:border-line disabled:bg-paper",
        ].join(" "),
        text: [
          "bg-transparent text-ink rounded-none border border-transparent px-2",
          "hover:bg-paper-2 active:bg-paper-2",
          "disabled:text-ink-3",
        ].join(" "),
      },
      size: {
        default: "min-h-11 px-4",
        compact: "min-h-11 px-2",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "default",
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  loading?: boolean;
}

export function Button({
  className,
  variant,
  size,
  asChild = false,
  loading = false,
  disabled,
  children,
  type = "button",
  ...props
}: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  const isDisabled = Boolean(disabled || loading);

  if (asChild) {
    return (
      <Comp
        className={cn(buttonVariants({ variant, size }), className)}
        aria-busy={loading || undefined}
        {...props}
      >
        {children}
      </Comp>
    );
  }

  return (
    <Comp
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    >
      {children}
      {loading ? (
        <span className="font-mono text-meta" aria-hidden="true">
          ...
        </span>
      ) : null}
    </Comp>
  );
}
