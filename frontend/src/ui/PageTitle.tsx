import type { FeatureKey } from "@/api/features";
import { cn } from "@/lib/cn";
import { MockMarker } from "@/ui/MockMarker";
import { Skeleton } from "@/ui/Skeleton";

export interface PageTitleProps {
  title: string;
  subtitle?: string;
  heroNumber?: string | number;
  heroLabel?: string;
  isMock?: boolean;
  mockFeature?: FeatureKey;
  loading?: boolean;
  className?: string;
}

export function PageTitle({
  title,
  subtitle,
  heroNumber,
  heroLabel,
  isMock = false,
  mockFeature,
  loading = false,
  className,
}: PageTitleProps) {
  return (
    <header className={cn("space-y-2", className)}>
      {loading ? (
        <div className="space-y-2">
          <Skeleton className="h-20 w-36" label="Loading count" />
        </div>
      ) : heroNumber !== undefined ? (
        <div className="space-y-1">
          <p className="font-mono text-[4rem] leading-none font-semibold tracking-tight tabular-nums text-ink sm:text-hero">
            {heroNumber}
          </p>
          {heroLabel ? <p className="text-lead text-ink-2">{heroLabel}</p> : null}
        </div>
      ) : null}
      <div className="flex flex-wrap items-baseline gap-4">
        <h1 className="text-[2rem] leading-[1.15] font-semibold tracking-tight text-ink sm:text-value">
          {title}
        </h1>
        <MockMarker isMock={isMock} feature={mockFeature} />
      </div>
      {subtitle ? <p className="text-body text-ink-2">{subtitle}</p> : null}
    </header>
  );
}
