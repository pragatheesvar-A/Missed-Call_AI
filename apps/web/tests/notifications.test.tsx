import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NotificationsBell } from "@/components/layout/notifications-bell";
import { filterNotifications, notificationCategory, notificationHref } from "@/lib/notifications";

const push = vi.fn();
const apiFetch = vi.fn();
const mutate = vi.fn();
const state = vi.hoisted(() => ({ data: undefined as unknown }));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate }) }));
vi.mock("@/lib/api/client", () => ({ apiFetch: (...a: unknown[]) => apiFetch(...a) }));
vi.mock("@/lib/api/hooks", () => ({ useNotifications: () => ({ data: state.data }) }));

const n = (over: Record<string, unknown>) => ({
  id: "n1", type: "lead.qualified", title: "Rahul Kumar is a qualified lead", body: "Everything needed.",
  data: { lead_id: "L1", conversation_id: "C1" }, read_at: null, created_at: new Date().toISOString(), ...over,
});

beforeEach(() => {
  push.mockReset(); apiFetch.mockReset().mockResolvedValue({}); mutate.mockReset();
  state.data = undefined;
});

describe("where a notification leads", () => {
  it("goes to the most specific screen", () => {
    expect(notificationHref({ type: "appointment.requested", data: { appointment_id: "A", lead_id: "L" } })).toBe("/appointments");
    expect(notificationHref({ type: "lead.qualified", data: { lead_id: "L", conversation_id: "C" } })).toBe("/conversations/C");
    expect(notificationHref({ type: "lead.new", data: { lead_id: "L" } })).toBe("/leads/L");
    expect(notificationHref({ type: "billing.payment_failed", data: { subscription_id: "S" } })).toBe("/billing");
    expect(notificationHref({ type: "x", data: {} })).toBe("/dashboard");
  });
});

describe("notification bell", () => {
  it("shows the unread count from the server, not just the visible page", () => {
    state.data = { items: [n({})], unread: 12 };
    render(<NotificationsBell />);
    expect(screen.getByRole("button", { name: "Notifications, 12 unread" })).toBeInTheDocument();
    expect(screen.getByText("9+")).toBeInTheDocument();
  });

  it("is quiet and says so when there is nothing", () => {
    state.data = { items: [], unread: 0 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    expect(screen.getByText(/all caught up/)).toBeInTheDocument();
  });

  it("opening a notification marks it read and navigates", async () => {
    state.data = { items: [n({})], unread: 1 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications, 1 unread/ }));
    fireEvent.click(screen.getByText("Rahul Kumar is a qualified lead"));
    expect(push).toHaveBeenCalledWith("/conversations/C1");
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/notifications/n1/read", { method: "POST" }));
  });

  it("does not call the server again for one that is already read, and still navigates", () => {
    state.data = { items: [n({ read_at: new Date().toISOString() })], unread: 0 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    fireEvent.click(screen.getByText("Rahul Kumar is a qualified lead"));
    expect(push).toHaveBeenCalledOnce();
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it("navigation still works if marking as read fails", async () => {
    apiFetch.mockRejectedValue(new Error("offline"));
    state.data = { items: [n({})], unread: 1 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications, 1 unread/ }));
    fireEvent.click(screen.getByText("Rahul Kumar is a qualified lead"));
    await waitFor(() => expect(apiFetch).toHaveBeenCalled());
    expect(push).toHaveBeenCalledOnce();
  });

  it("'Mark all as read' calls the server", async () => {
    state.data = { items: [n({})], unread: 1 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications, 1 unread/ }));
    fireEvent.click(screen.getByText("Mark all as read"));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/notifications/read-all", { method: "POST" }));
  });
});

describe("notification categories", () => {
  it("puts every type in one tab, and unknown types under System", () => {
    const cat = (type: string) => notificationCategory({ type });
    expect(cat("lead.new")).toBe("calls");
    expect(cat("lead.qualified")).toBe("leads");
    expect(cat("lead.urgent")).toBe("leads");
    expect(cat("conversation.needs_human")).toBe("messages");
    expect(cat("appointment.requested")).toBe("appointments");
    expect(cat("billing.payment_failed")).toBe("system");
    expect(cat("something.new")).toBe("system");
  });

  it("filters by tab, and Unread means not yet read", () => {
    const list = [
      { type: "lead.new", read_at: null },
      { type: "lead.qualified", read_at: "2026-09-21T10:00:00Z" },
      { type: "billing.locked", read_at: null },
    ];
    expect(filterNotifications(list, "all")).toHaveLength(3);
    expect(filterNotifications(list, "unread").map((n) => n.type)).toEqual(["lead.new", "billing.locked"]);
    expect(filterNotifications(list, "leads").map((n) => n.type)).toEqual(["lead.qualified"]);
    expect(filterNotifications(list, "system").map((n) => n.type)).toEqual(["billing.locked"]);
    expect(filterNotifications(list, "appointments")).toEqual([]);
  });

  it("the bell shows the tabs, filters the list, and says when a category is empty", () => {
    state.data = { items: [n({}), n({ id: "n2", type: "billing.locked", title: "Your subscription is on hold", data: {} })], unread: 2 };
    render(<NotificationsBell />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications, 2 unread/ }));
    expect(screen.getByRole("tablist", { name: "Notification categories" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /System/ }));
    expect(screen.getByText("Your subscription is on hold")).toBeInTheDocument();
    expect(screen.queryByText("Rahul Kumar is a qualified lead")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: /Appointments/ }));
    expect(screen.getByText("Nothing in this category.")).toBeInTheDocument();
  });
});
