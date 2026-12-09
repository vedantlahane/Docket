import type {
  BatchApproveIn,
  BatchApproveOut,
  ClaimStatus,
  ReviewDecisionIn,
  ReviewDecisionOut,
  ReviewQueueList,
  RiskLevel,
} from "@/api/schemas";

export interface QueueListParams {
  status?: ClaimStatus;
  risk?: RiskLevel;
  search?: string;
  cursor?: string;
  limit?: number;
  offset?: number;
}

export interface ReviewsPort {
  listQueue(params?: QueueListParams): Promise<ReviewQueueList>;
  submitDecision(claimId: string, input: ReviewDecisionIn): Promise<ReviewDecisionOut>;
  listDecisions(claimId: string): Promise<ReviewDecisionOut[]>;
  batchApprove(input: BatchApproveIn): Promise<BatchApproveOut>;
}
