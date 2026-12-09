import * as TabsPrimitive from "@radix-ui/react-tabs";
import type * as React from "react";
import { cn } from "@/lib/cn";

export const Tabs = TabsPrimitive.Root;

export function TabsList({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>) {
  return (
    <TabsPrimitive.List
      className={cn("inline-flex w-full items-center gap-6 border-b border-line", className)}
      {...props}
    />
  );
}

export function TabsTrigger({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      className={cn(
        "inline-flex min-h-11 cursor-pointer items-center border-b-2 border-transparent pb-2 text-body text-ink-2 transition-colors duration-150 ease-out",
        "hover:text-ink focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
        "data-[state=active]:border-ink data-[state=active]:font-semibold data-[state=active]:text-ink",
        "disabled:pointer-events-none disabled:text-ink-3",
        className,
      )}
      {...props}
    />
  );
}

export function TabsContent({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      className={cn(
        "pt-6 focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
        className,
      )}
      {...props}
    />
  );
}
