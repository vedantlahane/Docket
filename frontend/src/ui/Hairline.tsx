import type * as React from "react";
import { cn } from "@/lib/cn";

export interface HairlineProps extends React.HTMLAttributes<HTMLHRElement> {
  orientation?: "horizontal" | "vertical";
}

export function Hairline({ orientation = "horizontal", className, ...props }: HairlineProps) {
  if (orientation === "vertical") {
    return (
      <hr
        aria-orientation="vertical"
        className={cn("h-auto w-px self-stretch border-0 bg-line", className)}
        {...props}
      />
    );
  }

  return (
    <hr
      aria-orientation="horizontal"
      className={cn("h-px w-full border-0 bg-line", className)}
      {...props}
    />
  );
}
