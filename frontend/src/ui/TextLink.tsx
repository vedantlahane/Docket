import { Slot } from "@radix-ui/react-slot";
import type * as React from "react";
import { cn } from "@/lib/cn";

export interface TextLinkProps extends React.AnchorHTMLAttributes<HTMLAnchorElement> {
  asChild?: boolean;
  active?: boolean;
  disabled?: boolean;
  loading?: boolean;
  arrow?: "right" | "left";
}

export function TextLink({
  asChild = false,
  active = false,
  disabled = false,
  loading = false,
  arrow,
  className,
  children,
  onClick,
  ...props
}: TextLinkProps) {
  const Comp = asChild ? Slot : "a";

  const content = (
    <>
      {arrow === "left" ? <span aria-hidden="true">&lt;-</span> : null}
      <span>{children}</span>
      {arrow === "right" ? <span aria-hidden="true">-&gt;</span> : null}
      {loading ? (
        <span className="font-mono text-meta" aria-hidden="true">
          ...
        </span>
      ) : null}
    </>
  );

  return (
    <Comp
      aria-current={active ? "page" : undefined}
      aria-disabled={disabled || loading ? true : undefined}
      aria-busy={loading || undefined}
      tabIndex={disabled ? -1 : props.tabIndex}
      onClick={(event: React.MouseEvent<HTMLAnchorElement>) => {
        if (disabled || loading) {
          event.preventDefault();
          return;
        }
        onClick?.(event);
      }}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 text-body transition-colors duration-150 ease-out",
        "underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
        active ? "font-semibold text-ink underline" : "text-ink-2 hover:text-ink",
        disabled || loading ? "pointer-events-none text-ink-3 no-underline" : "cursor-pointer",
        className,
      )}
      {...props}
    >
      {asChild ? children : content}
    </Comp>
  );
}
