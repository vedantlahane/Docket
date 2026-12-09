import { DocketApiError } from "@/api/client";
import type { ChatPort } from "@/api/ports";

export const realChatAdapter: ChatPort = {
  async listMessages() {
    throw new DocketApiError("Policy chat endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },
  async askWhy() {
    throw new DocketApiError("Policy chat endpoint is not implemented on the backend.", {
      status: 501,
      code: "NOT_IMPLEMENTED",
    });
  },
};
