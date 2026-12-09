import type {
  AuditChainVerify,
  AuditEvent,
  EvalResult,
  FailureSimulationConfig,
  InsightsSnapshot,
  Job,
} from "@/api/schemas";

export interface AuditListParams {
  claimId?: string;
  eventType?: string;
  limit?: number;
  offset?: number;
}

export interface OpsPort {
  listAuditEvents(params?: AuditListParams): Promise<AuditEvent[]>;
  verifyAuditChain(): Promise<AuditChainVerify>;
  getInsights(): Promise<InsightsSnapshot>;
  runEvaluation(datasetName?: string): Promise<EvalResult>;
  listJobs(): Promise<Job[]>;
  retryJob(jobId: string): Promise<Job>;
  getFailureSimulation(): Promise<FailureSimulationConfig>;
  setFailureSimulation(config: FailureSimulationConfig): Promise<FailureSimulationConfig>;
}
