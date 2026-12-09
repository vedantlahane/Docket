import type { Notification } from "@/api/schemas";

export interface NotificationsPort {
  list(params?: { unreadOnly?: boolean; limit?: number; offset?: number }): Promise<Notification[]>;
  markRead(notificationId: string): Promise<Notification>;
}
