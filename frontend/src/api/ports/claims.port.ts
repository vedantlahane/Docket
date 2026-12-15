import type {
  ClaimCreateIn,
  ClaimDetail,
  ClaimDocument,
  ClaimList,
  ClaimStatus,
  ClaimTrace,
  ClarificationReplyIn,
  DocumentType,
  Finding,
  ManualCorrectionIn,
  ProcessingStatusEvent,
} from "@/api/schemas";

export interface ClaimsListParams {
  status?: ClaimStatus;
  category?: string;
  limit?: number;
  offset?: number;
}

export interface ClaimsPort {
  list(params?: ClaimsListParams): Promise<ClaimList>;
  get(claimId: string): Promise<ClaimDetail>;
  submit(input: ClaimCreateIn): Promise<ClaimDetail>;
  uploadDocument(
    claimId: string,
    file: File,
    documentType?: DocumentType,
    onProgress?: (percent: number) => void,
  ): Promise<ClaimDocument>;
  getDocumentObjectUrl(documentId: string): Promise<string>;
  deleteDocument(claimId: string, documentId: string): Promise<void>;
  process(claimId: string): Promise<ClaimDetail>;
  getFindings(claimId: string): Promise<Finding[]>;
  getTrace(claimId: string): Promise<ClaimTrace>;
  manualCorrection(claimId: string, input: ManualCorrectionIn): Promise<ClaimDetail>;
  replyClarification(claimId: string, input: ClarificationReplyIn): Promise<ClaimDetail>;
  streamStatus(
    claimId: string,
    handlers: {
      onEvent: (event: ProcessingStatusEvent) => void;
      onError?: (error: Error) => void;
      onFallbackPolling?: () => void;
    },
  ): () => void;
}
