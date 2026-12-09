import { createEnv } from "@t3-oss/env-core";
import { z } from "zod";

const booleanFlag = z.enum(["true", "false"]).optional().default("false");

const runtimeConfig = typeof window !== "undefined" ? (window.__DOCKET_CONFIG__ ?? {}) : {};
const metaEnv = (
  typeof import.meta !== "undefined" && import.meta.env ? import.meta.env : {}
) as Record<string, string | boolean | undefined>;

function readFlag(
  runtimeValue: string | undefined,
  envKey: string,
  fallback: "true" | "false" = "false",
): "true" | "false" {
  const raw = runtimeValue ?? (typeof metaEnv[envKey] === "string" ? metaEnv[envKey] : undefined);
  if (raw === "true" || raw === "false") {
    return raw;
  }
  return fallback;
}

const isDev = Boolean(metaEnv.DEV);

export const env = createEnv({
  clientPrefix: "VITE_",
  client: {
    VITE_API_URL: z.string().default("/api/v1"),
    VITE_MOCK_MODE: booleanFlag,
    VITE_SHOW_MOCK_MARKERS: booleanFlag,
    VITE_DEMO_MODE: booleanFlag,
  },
  runtimeEnv: {
    VITE_API_URL:
      runtimeConfig.API_URL ||
      (typeof metaEnv.VITE_API_URL === "string" ? metaEnv.VITE_API_URL : undefined) ||
      "/api/v1",
    VITE_MOCK_MODE: readFlag(runtimeConfig.MOCK_MODE, "VITE_MOCK_MODE", "false"),
    VITE_SHOW_MOCK_MARKERS: readFlag(
      runtimeConfig.SHOW_MOCK_MARKERS,
      "VITE_SHOW_MOCK_MARKERS",
      isDev ? "true" : "false",
    ),
    VITE_DEMO_MODE: readFlag(runtimeConfig.DEMO_MODE, "VITE_DEMO_MODE", isDev ? "true" : "false"),
  },
  emptyStringAsUndefined: true,
});

export function isFlagEnabled(value: "true" | "false"): boolean {
  return value === "true";
}

export function readFeatureEnvOverride(featureEnvKey: string): boolean | null {
  const raw = metaEnv[featureEnvKey];
  if (raw === "true") {
    return true;
  }
  if (raw === "false") {
    return false;
  }
  return null;
}
