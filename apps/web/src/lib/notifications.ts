import type { AppNotification } from "@/lib/api/types";

/** Where clicking a notification should take the owner: the most specific screen the event refers to. */
export function notificationHref(n: Pick<AppNotification, "type" | "data">): string {
  if (n.type.startsWith("billing.")) return "/billing";
  if (n.type.startsWith("appointment.")) return "/appointments";
  if (n.data.conversation_id) return `/conversations/${n.data.conversation_id}`;
  if (n.data.lead_id) return `/leads/${n.data.lead_id}`;
  return "/dashboard";
}

/** Urgent alerts are drawn differently, so they are never missed among routine ones. */
export const isUrgent = (n: Pick<AppNotification, "type">): boolean => n.type === "lead.urgent";

export type NotificationTab = "all" | "unread" | "calls" | "leads" | "messages" | "appointments" | "system";

export const NOTIFICATION_TABS: { id: NotificationTab; label: string }[] = [
  { id: "all", label: "All" },
  { id: "unread", label: "Unread" },
  { id: "calls", label: "Calls" },
  { id: "leads", label: "Leads" },
  { id: "messages", label: "Messages" },
  { id: "appointments", label: "Appointments" },
  { id: "system", label: "System" },
];

/**
 * Which tab a notification belongs to, from its type. There is no "AI" tab: no notification type is specific to the
 * assistant (its work shows up as leads, messages and appointments), so an empty tab would only be decoration.
 */
export function notificationCategory(n: Pick<AppNotification, "type">): Exclude<NotificationTab, "all" | "unread"> {
  if (n.type === "lead.new") return "calls"; // "New missed call from ..." (or a customer-first message)
  if (n.type.startsWith("lead.")) return "leads";
  if (n.type.startsWith("conversation.")) return "messages";
  if (n.type.startsWith("appointment.")) return "appointments";
  return "system"; // billing.* and anything new
}

export function filterNotifications<T extends Pick<AppNotification, "type" | "read_at">>(items: T[], tab: NotificationTab): T[] {
  if (tab === "all") return items;
  if (tab === "unread") return items.filter((n) => !n.read_at);
  return items.filter((n) => notificationCategory(n) === tab);
}
