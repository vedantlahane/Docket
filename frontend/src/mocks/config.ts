import type { FailureSimulationConfig } from "@/api/schemas";

export interface MockRuntimeControls {
  minLatencyMs: number;
  maxLatencyMs: number;
  errorRate: number;
  timeoutRate: number;
  enforceFeatureFlags: boolean;
  failureSimulation: FailureSimulationConfig;
}

const isTestEnv = Boolean(
  typeof import.meta !== "undefined" &&
    (import.meta as { env?: { VITEST?: string; MODE?: string } }).env?.MODE === "test",
);

export const mockRuntimeControls: MockRuntimeControls = {
  minLatencyMs: isTestEnv ? 0 : 200,
  maxLatencyMs: isTestEnv ? 0 : 1200,
  errorRate: 0,
  timeoutRate: 0,
  enforceFeatureFlags: false,
  failureSimulation: {
    enabled: false,
    agent: "policy_rag",
    mode: "transient",
  },
};

export function setMockEnforceFeatureFlags(enforce: boolean): void {
  mockRuntimeControls.enforceFeatureFlags = enforce;
}

export function setMockLatencyRange(minMs: number, maxMs: number): void {
  mockRuntimeControls.minLatencyMs = Math.max(0, minMs);
  mockRuntimeControls.maxLatencyMs = Math.max(minMs, maxMs);
}

export function setMockFaultRates(options: { errorRate?: number; timeoutRate?: number }): void {
  if (options.errorRate !== undefined) {
    mockRuntimeControls.errorRate = options.errorRate;
  }
  if (options.timeoutRate !== undefined) {
    mockRuntimeControls.timeoutRate = options.timeoutRate;
  }
}

export async function waitMockDelay(): Promise<void> {
  const { minLatencyMs, maxLatencyMs } = mockRuntimeControls;
  if (maxLatencyMs <= 0) {
    return;
  }
  const ms =
    minLatencyMs >= maxLatencyMs
      ? minLatencyMs
      : Math.floor(minLatencyMs + Math.random() * (maxLatencyMs - minLatencyMs));
  if (ms > 0) {
    await new Promise((resolve) => setTimeout(resolve, ms));
  }
}
