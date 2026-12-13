import { cn } from "@/lib/cn";
import { formatAmount } from "@/lib/format";
import { Skeleton } from "@/ui/Skeleton";

export interface AmountProps {
  value: number | string | null | undefined;
  currency?: string;
  size?: "body" | "lead" | "value" | "hero";
  loading?: boolean;
  error?: boolean;
  emptyLabel?: string;
  className?: string;
}

const SIZE_CLASSES: Record<NonNullable<AmountProps["size"]>, string> = {
  body: "text-body",
  lead: "text-lead",
  value: "text-[2rem] leading-[1.15] font-semibold tracking-tight sm:text-value",
  hero: "text-[4rem] leading-none font-semibold tracking-tight sm:text-hero",
};

export function Amount({
  value,
  currency = "INR",
  size = "body",
  loading = false,
  error = false,
  emptyLabel = "—",
  className,
}: AmountProps) {
  if (loading) {
    return <Skeleton className={cn("inline-block h-4 w-20 align-middle", className)} />;
  }

  if (error) {
    return (
      <span className={cn("font-mono tabular-nums text-ink-2", SIZE_CLASSES[size], className)}>
        Unavailable
      </span>
    );
  }

  if (value === null || value === undefined || value === "") {
    return (
      <span className={cn("font-mono tabular-nums text-ink-2", SIZE_CLASSES[size], className)}>
        {emptyLabel}
      </span>
    );
  }

  return (
    <span className={cn("font-mono tabular-nums text-ink", SIZE_CLASSES[size], className)}>
      {formatAmount(value, currency)}
    </span>
  );
}
