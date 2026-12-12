import type { AskWhyIn, AskWhyResponse, ChatMessage } from "@/api/schemas";

export interface AskWhyStreamOptions {
  onDelta?: (delta: string) => void;
  signal?: AbortSignal;
}

export interface ChatPort {
  listMessages(claimId: string): Promise<ChatMessage[]>;
  askWhy(claimId: string, input: AskWhyIn, options?: AskWhyStreamOptions): Promise<AskWhyResponse>;
}
