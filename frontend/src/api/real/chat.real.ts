import { z } from "zod";
import { apiClient, parseErrorResponse } from "@/api/client";
import type { ChatPort } from "@/api/ports";
import { AskWhyResponseSchema, type ChatMessage, ChatMessageSchema } from "@/api/schemas";

const ChatHistoryOutSchema = z.object({
  messages: z.array(ChatMessageSchema),
});

export const realChatAdapter: ChatPort = {
  async listMessages(claimId): Promise<ChatMessage[]> {
    const { data, response } = await apiClient.GET("/api/v1/claims/{claim_id}/chat", {
      params: { path: { claim_id: claimId } },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return ChatHistoryOutSchema.parse(data).messages;
  },

  async askWhy(claimId, input) {
    const { data, response } = await apiClient.POST("/api/v1/claims/{claim_id}/chat", {
      params: { path: { claim_id: claimId } },
      body: { question: input.question },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return AskWhyResponseSchema.parse(data);
  },
};
