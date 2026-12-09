import type { AskWhyIn, AskWhyResponse, ChatMessage } from "@/api/schemas";

export interface ChatPort {
  listMessages(claimId: string): Promise<ChatMessage[]>;
  askWhy(claimId: string, input: AskWhyIn): Promise<AskWhyResponse>;
}
