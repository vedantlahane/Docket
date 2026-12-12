import { z } from "zod";
import { apiClient, parseErrorResponse, resolveApiUrl } from "@/api/client";
import type { ChatPort } from "@/api/ports";
import { AskWhyResponseSchema, type ChatMessage, ChatMessageSchema } from "@/api/schemas";
import { useAuthStore } from "@/lib/auth";

const ChatHistoryOutSchema = z.object({
  messages: z.array(ChatMessageSchema),
});

async function readSseChatResponse(response: Response, onDelta: (delta: string) => void) {
  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error("Streaming response body is unavailable.");
  }

  const decoder = new TextDecoder();
  let buffer = "";
  let finalPayload: unknown = null;

  const processBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) {
        eventName = rawLine.slice("event:".length).trim();
      } else if (rawLine.startsWith("data:")) {
        dataLines.push(rawLine.slice("data:".length).trimStart());
      }
    }
    if (dataLines.length === 0) {
      return;
    }
    const rawData = dataLines.join("\n");
    const parsed = JSON.parse(rawData) as Record<string, unknown>;
    if (eventName === "delta" && typeof parsed.delta === "string") {
      onDelta(parsed.delta);
    } else if (eventName === "done") {
      finalPayload = parsed;
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let separatorIndex = buffer.indexOf("\n\n");
    while (separatorIndex !== -1) {
      const block = buffer.slice(0, separatorIndex);
      buffer = buffer.slice(separatorIndex + 2);
      if (block.trim()) {
        processBlock(block);
      }
      separatorIndex = buffer.indexOf("\n\n");
    }
  }

  if (buffer.trim()) {
    processBlock(buffer);
  }

  if (!finalPayload) {
    throw new Error("Stream ended before completion payload arrived.");
  }
  return AskWhyResponseSchema.parse(finalPayload);
}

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

  async askWhy(claimId, input, options) {
    if (options?.onDelta) {
      const token = useAuthStore.getState().accessToken;
      const headers = new Headers({
        "Content-Type": "application/json",
        Accept: "text/event-stream, application/json",
      });
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
      const response = await fetch(resolveApiUrl(`/api/v1/claims/${claimId}/chat?stream=true`), {
        method: "POST",
        headers,
        body: JSON.stringify({ question: input.question }),
        signal: options.signal,
      });
      if (!response.ok) {
        throw await parseErrorResponse(response);
      }
      const contentType = (response.headers.get("content-type") ?? "").toLowerCase();
      if (contentType.includes("text/event-stream") && response.body) {
        return readSseChatResponse(response, options.onDelta);
      }
      const json = (await response.json()) as unknown;
      return AskWhyResponseSchema.parse(json);
    }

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
