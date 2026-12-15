import type {
  PolicyDoc,
  PolicyIngestionResult,
  PolicySearchIn,
  PolicySearchOut,
  Rule,
  RuleCreateIn,
  RuleUpdateIn,
} from "@/api/schemas";

export interface PolicyUploadInput {
  title: string;
  category: string;
  version: string;
  effectiveDate: string;
  file: File;
}

export interface RulesListParams {
  policyId?: string;
  category?: string;
  asOfDate?: string;
  verifiedOnly?: boolean;
  isVerified?: boolean;
  includeInactive?: boolean;
}

export interface PoliciesPort {
  list(params?: { category?: string; activeOnly?: boolean }): Promise<PolicyDoc[]>;
  get(policyId: string): Promise<PolicyDoc>;
  upload(input: PolicyUploadInput, onProgress?: (percent: number) => void): Promise<PolicyDoc>;
  ingest(policyId: string): Promise<PolicyIngestionResult>;
  deactivate(policyId: string): Promise<PolicyDoc>;
  activate(policyId: string): Promise<PolicyDoc>;
  remove(policyId: string): Promise<void>;
  search(input: PolicySearchIn): Promise<PolicySearchOut>;
  listRules(params?: RulesListParams): Promise<Rule[]>;
  createRule(input: RuleCreateIn): Promise<Rule>;
  updateRule(ruleId: string, input: RuleUpdateIn): Promise<Rule>;
  verifyRule(ruleId: string): Promise<Rule>;
  deleteRule(ruleId: string): Promise<void>;
}
