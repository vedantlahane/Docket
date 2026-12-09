import * as SwitchPrimitive from "@radix-ui/react-switch";
import type * as React from "react";
import { cn } from "@/lib/cn";

export interface SwitchProps extends React.ComponentPropsWithoutRef<typeof SwitchPrimitive.Root> {
  label?: string;
}

export function Switch({ className, label, ...props }: SwitchProps) {
  return (
    <SwitchPrimitive.Root
      aria-label={label}
      className={cn(
        "peer inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-input border border-line bg-paper-2 p-0.5",
        "transition-colors duration-150 ease-out",
        "focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
        "data-[state=checked]:border-ink data-[state=checked]:bg-ink",
        "disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb
        className={cn(
          "pointer-events-none block size-4 rounded-none bg-ink transition-transform duration-150 ease-out",
          "data-[state=checked]:translate-x-5 data-[state=checked]:bg-paper",
        )}
      />
    </SwitchPrimitive.Root>
  );
}
