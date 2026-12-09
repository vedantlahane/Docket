import { cn } from "@/lib/cn";

export type DotTone = "high" | "medium" | "low" | "neutral";
export type DotState = "solid" | "empty" | "pulse";

export interface DotProps {
  tone: DotTone;
  label: string;
  state?: DotState;
  className?: string;
}

const TONE_CLASSES: Record<DotTone, string> = {
  high: "bg-risk-high border-risk-high",
  medium: "bg-risk-mid border-risk-mid",
  low: "bg-risk-low border-risk-low",
  neutral: "bg-ink-2 border-ink-2",
};

export function Dot({ tone, label, state = "solid", className }: DotProps) {
  const isEmpty = state === "empty";
  const isPulse = state === "pulse";

  return (
    <span className={cn("inline-flex items-center gap-2 text-body text-ink", className)}>
      <span
        aria-hidden="true"
        className={cn(
          "inline-block size-2 shrink-0 rounded-full border transition-colors duration-150",
          isEmpty ? "bg-transparent border-ink-2" : TONE_CLASSES[tone],
          isPulse && "animate-pulse motion-reduce:animate-none",
        )}
      />
      <span>{label}</span>
    </span>
  );
}
