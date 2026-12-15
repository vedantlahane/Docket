import { isFeatureMocked } from "@/api/features";
import {
  mockAuthAdapter,
  mockChatAdapter,
  mockClaimsAdapter,
  mockNotificationsAdapter,
  mockOpsAdapter,
  mockPoliciesAdapter,
  mockReviewsAdapter,
} from "@/api/mock/adapters";
import type {
  AuthPort,
  ChatPort,
  ClaimsPort,
  NotificationsPort,
  OpsPort,
  PoliciesPort,
  ReviewsPort,
} from "@/api/ports";
import { realAuthAdapter } from "@/api/real/auth.real";
import { realChatAdapter } from "@/api/real/chat.real";
import { realClaimsAdapter } from "@/api/real/claims.real";
import { realNotificationsAdapter } from "@/api/real/notifications.real";
import { realOpsAdapter } from "@/api/real/ops.real";
import { realPoliciesAdapter } from "@/api/real/policies.real";
import { realReviewsAdapter } from "@/api/real/reviews.real";

export interface DocketPorts {
  auth: AuthPort;
  claims: ClaimsPort;
  reviews: ReviewsPort;
  policies: PoliciesPort;
  chat: ChatPort;
  ops: OpsPort;
  notifications: NotificationsPort;
}

export const docketPorts: DocketPorts = {
  auth: {
    login: (input) => (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).login(input),
    register: (input) =>
      (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).register(input),
    refresh: () => (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).refresh(),
    bootstrapStatus: () =>
      (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).bootstrapStatus(),
    bootstrapAdmin: (input) =>
      (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).bootstrapAdmin(input),
    me: () => (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).me(),
    createUser: (input) =>
      (isFeatureMocked("rbac") ? mockAuthAdapter : realAuthAdapter).createUser(input),
    logout: () => (isFeatureMocked("auth") ? mockAuthAdapter : realAuthAdapter).logout(),
  },
  claims: {
    list: (params) =>
      (isFeatureMocked("claim_list_detail") ? mockClaimsAdapter : realClaimsAdapter).list(params),
    get: (claimId) =>
      (isFeatureMocked("claim_list_detail") ? mockClaimsAdapter : realClaimsAdapter).get(claimId),
    submit: (input) =>
      (isFeatureMocked("claim_submit") ? mockClaimsAdapter : realClaimsAdapter).submit(input),
    uploadDocument: (claimId, file, docType, onProgress) =>
      (isFeatureMocked("claim_submit") ? mockClaimsAdapter : realClaimsAdapter).uploadDocument(
        claimId,
        file,
        docType,
        onProgress,
      ),
    getDocumentObjectUrl: (documentId) =>
      (isFeatureMocked("document_retrieval")
        ? mockClaimsAdapter
        : realClaimsAdapter
      ).getDocumentObjectUrl(documentId),
    deleteDocument: (claimId, documentId) =>
      (isFeatureMocked("claim_submit") ? mockClaimsAdapter : realClaimsAdapter).deleteDocument(
        claimId,
        documentId,
      ),
    process: (claimId) =>
      (isFeatureMocked("claim_submit") ? mockClaimsAdapter : realClaimsAdapter).process(claimId),
    getFindings: (claimId) =>
      (isFeatureMocked("claim_findings") ? mockClaimsAdapter : realClaimsAdapter).getFindings(
        claimId,
      ),
    getTrace: (claimId) =>
      (isFeatureMocked("workflow_trace") ? mockClaimsAdapter : realClaimsAdapter).getTrace(claimId),
    manualCorrection: (claimId, input) =>
      (isFeatureMocked("manual_correction_resume")
        ? mockClaimsAdapter
        : realClaimsAdapter
      ).manualCorrection(claimId, input),
    replyClarification: (claimId, input) =>
      (isFeatureMocked("clarification_roundtrip")
        ? mockClaimsAdapter
        : realClaimsAdapter
      ).replyClarification(claimId, input),
    streamStatus: (claimId, handlers) =>
      (isFeatureMocked("sse_stream") ? mockClaimsAdapter : realClaimsAdapter).streamStatus(
        claimId,
        handlers,
      ),
  },
  reviews: {
    listQueue: (params) =>
      (isFeatureMocked("claim_list_detail") ? mockReviewsAdapter : realReviewsAdapter).listQueue(
        params,
      ),
    submitDecision: (claimId, input) =>
      (isFeatureMocked("human_decision") ? mockReviewsAdapter : realReviewsAdapter).submitDecision(
        claimId,
        input,
      ),
    listDecisions: (claimId) =>
      (isFeatureMocked("human_decision") ? mockReviewsAdapter : realReviewsAdapter).listDecisions(
        claimId,
      ),
    batchApprove: (input) =>
      (isFeatureMocked("fast_lane_batch") ? mockReviewsAdapter : realReviewsAdapter).batchApprove(
        input,
      ),
  },
  policies: {
    list: (params) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).list(
        params,
      ),
    get: (policyId) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).get(
        policyId,
      ),
    upload: (input) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).upload(
        input,
      ),
    ingest: (policyId) =>
      (isFeatureMocked("policy_ingestion") ? mockPoliciesAdapter : realPoliciesAdapter).ingest(
        policyId,
      ),
    deactivate: (policyId) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).deactivate(
        policyId,
      ),
    activate: (policyId) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).activate(
        policyId,
      ),
    remove: (policyId) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).remove(
        policyId,
      ),
    search: (input) =>
      (isFeatureMocked("policy_management") ? mockPoliciesAdapter : realPoliciesAdapter).search(
        input,
      ),
    listRules: (params) =>
      (isFeatureMocked("structured_rules") ? mockPoliciesAdapter : realPoliciesAdapter).listRules(
        params,
      ),
    createRule: (input) =>
      (isFeatureMocked("structured_rules") ? mockPoliciesAdapter : realPoliciesAdapter).createRule(
        input,
      ),
    updateRule: (ruleId, input) =>
      (isFeatureMocked("structured_rules") ? mockPoliciesAdapter : realPoliciesAdapter).updateRule(
        ruleId,
        input,
      ),
    verifyRule: (ruleId) =>
      (isFeatureMocked("structured_rules") ? mockPoliciesAdapter : realPoliciesAdapter).verifyRule(
        ruleId,
      ),
    deleteRule: (ruleId) =>
      (isFeatureMocked("structured_rules") ? mockPoliciesAdapter : realPoliciesAdapter).deleteRule(
        ruleId,
      ),
  },
  chat: {
    listMessages: (claimId) =>
      (isFeatureMocked("policy_chat") ? mockChatAdapter : realChatAdapter).listMessages(claimId),
    askWhy: (claimId, input, options) =>
      (isFeatureMocked("policy_chat") ? mockChatAdapter : realChatAdapter).askWhy(
        claimId,
        input,
        options,
      ),
  },
  ops: {
    listAuditEvents: (params) =>
      (isFeatureMocked("audit_events") ? mockOpsAdapter : realOpsAdapter).listAuditEvents(params),
    verifyAuditChain: () =>
      (isFeatureMocked("audit_chain_verify") ? mockOpsAdapter : realOpsAdapter).verifyAuditChain(),
    exportAuditCsv: (params) =>
      (isFeatureMocked("audit_events") ? mockOpsAdapter : realOpsAdapter).exportAuditCsv(params),
    getInsights: () =>
      (isFeatureMocked("insights_metrics") ? mockOpsAdapter : realOpsAdapter).getInsights(),
    runEvaluation: (datasetName) =>
      (isFeatureMocked("eval_runner") ? mockOpsAdapter : realOpsAdapter).runEvaluation(datasetName),
    listJobs: () =>
      (isFeatureMocked("failed_jobs_retry") ? mockOpsAdapter : realOpsAdapter).listJobs(),
    retryJob: (jobId) =>
      (isFeatureMocked("failed_jobs_retry") ? mockOpsAdapter : realOpsAdapter).retryJob(jobId),
    getFailureSimulation: () =>
      (isFeatureMocked("failure_simulation")
        ? mockOpsAdapter
        : realOpsAdapter
      ).getFailureSimulation(),
    setFailureSimulation: (config) =>
      (isFeatureMocked("failure_simulation")
        ? mockOpsAdapter
        : realOpsAdapter
      ).setFailureSimulation(config),
    drainClaims: () =>
      (isFeatureMocked("failed_jobs_retry") ? mockOpsAdapter : realOpsAdapter).drainClaims(),
    drainPolicies: () =>
      (isFeatureMocked("policy_ingestion") ? mockOpsAdapter : realOpsAdapter).drainPolicies(),
    getReadiness: () =>
      (isFeatureMocked("failed_jobs_retry") ? mockOpsAdapter : realOpsAdapter).getReadiness(),
  },
  notifications: {
    list: (params) =>
      (isFeatureMocked("notifications") ? mockNotificationsAdapter : realNotificationsAdapter).list(
        params,
      ),
    markRead: (notificationId) =>
      (isFeatureMocked("notifications")
        ? mockNotificationsAdapter
        : realNotificationsAdapter
      ).markRead(notificationId),
  },
};
