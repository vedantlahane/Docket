import { type FeatureKey, isFeatureMocked } from "@/api/features";
import { cn } from "@/lib/cn";
import { env, isFlagEnabled } from "@/lib/env";

export interface MockMarkerProps {
  isMock?: boolean;
  feature?: FeatureKey;
  label?: string;
  className?: string;
}

export function MockMarker({ isMock, feature, label = "mock", className }: MockMarkerProps) {
  const active = feature ? isFeatureMocked(feature) : Boolean(isMock);
  if (!active || !isFlagEnabled(env.VITE_SHOW_MOCK_MARKERS)) {
    return null;
  }

  return (
    <span
      className={cn("font-mono text-meta lowercase text-ink-2 select-none", className)}
      title="Mocked endpoint (see docs/BACKEND_GAPS.md)"
    >
      {label}
    </span>
  );
}
