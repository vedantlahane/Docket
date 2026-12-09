import { useEffect, useState } from "react";
import { cn } from "@/lib/cn";

export interface SkeletonProps extends React.HTMLAttributes<HTMLDivElement> {
  label?: string;
}

export function Skeleton({ className, label = "Loading", ...props }: SkeletonProps) {
  return (
    <div
      role="status"
      aria-label={label}
      className={cn(
        "animate-pulse motion-reduce:animate-none bg-paper-2 border border-line rounded-none",
        className,
      )}
      {...props}
    />
  );
}

export function useDelayedLoading(isLoading: boolean, delayMs = 250): boolean {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!isLoading) {
      setVisible(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setVisible(true);
    }, delayMs);
    return () => {
      window.clearTimeout(timer);
    };
  }, [isLoading, delayMs]);

  return isLoading && visible;
}
