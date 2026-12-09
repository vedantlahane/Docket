import { apiClient, parseErrorResponse } from "@/api/client";
import type { NotificationsPort } from "@/api/ports";
import { mapNotification } from "@/api/real/mappers";

export const realNotificationsAdapter: NotificationsPort = {
  async list(params) {
    const { data, response } = await apiClient.GET("/api/v1/notifications", {
      params: {
        query: {
          unread_only: params?.unreadOnly,
          limit: params?.limit,
          offset: params?.offset,
        },
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return data.map(mapNotification);
  },

  async markRead(notificationId) {
    const { data, response } = await apiClient.POST(
      "/api/v1/notifications/{notification_id}/read",
      {
        params: { path: { notification_id: notificationId } },
      },
    );
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapNotification(data);
  },
};
