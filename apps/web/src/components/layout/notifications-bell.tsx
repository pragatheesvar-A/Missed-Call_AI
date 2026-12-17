"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { Popover } from "@/components/layout/menu";
import { BellIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api/client";
import { useNotifications } from "@/lib/api/hooks";
import type { AppNotification } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";
import { filterNotifications, isUrgent, NOTIFICATION_TABS, notificationHref, type NotificationTab } from "@/lib/notifications";

/** The bell: the team's persisted notifications. Opening one marks it read and goes to the right screen. */
export function NotificationsBell() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const { data } = useNotifications();
  const [tab, setTab] = useState<NotificationTab>("all");
  const all = data?.items ?? [];
  const items = filterNotifications(all, tab);
  const unread = data?.unread ?? 0;

  const refresh = () => mutate((key) => Array.isArray(key) && key[0] === "/notifications");

  async function open(n: AppNotification, close: () => void) {
    close();
    router.push(notificationHref(n));
    if (!n.read_at) {
      try {
        await apiFetch(`/notifications/${n.id}/read`, { method: "POST" });
        await refresh();
      } catch {
        /* the navigation already happened; the badge corrects itself on the next refresh */
      }
    }
  }

  async function readAll() {
    try {
      await apiFetch("/notifications/read-all", { method: "POST" });
      await refresh();
    } catch {
      /* stays unread; the owner can try again */
    }
  }

  return (
    <Popover
      label="Notifications"
      width="w-[22rem] max-w-[calc(100vw-2rem)]"
      trigger={({ open: isOpen, toggle }) => (
        <button
          type="button"
          data-trigger
          onClick={toggle}
          aria-expanded={isOpen}
          aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
          className="relative flex h-10 w-10 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
        >
          <BellIcon />
          {unread > 0 && (
            <span className="tnum absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-indigo-600 px-1 text-[10px] font-semibold text-white ring-2 ring-white" aria-hidden="true">
              {unread > 9 ? "9+" : unread}
            </span>
          )}
        </button>
      )}
    >
      {(close) => (
        <div>
          <div className="flex items-center justify-between px-2.5 pb-1 pt-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Notifications</p>
            {unread > 0 && (
              <button type="button" onClick={readAll} className="text-xs font-medium text-indigo-600 hover:text-indigo-700">
                Mark all as read
              </button>
            )}
          </div>
          <div role="tablist" aria-label="Notification categories" className="flex gap-1 overflow-x-auto px-2 pb-1.5">
            {NOTIFICATION_TABS.map((t) => {
              const count = filterNotifications(all, t.id).length;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === t.id}
                  onClick={() => setTab(t.id)}
                  className={cx(
                    "shrink-0 rounded-full px-2.5 py-1 text-xs font-medium transition",
                    tab === t.id ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200",
                  )}
                >
                  {t.label}
                  {t.id !== "all" && count > 0 ? <span className="tnum ml-1">{count}</span> : null}
                </button>
              );
            })}
          </div>
          {items.length === 0 ? (
            <p className="px-2.5 py-4 text-sm text-slate-500">
              {tab === "all" ? "You're all caught up." : "Nothing in this category."}
            </p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {items.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => open(n, close)}
                    className="flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition hover:bg-slate-50"
                  >
                    <span
                      className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.read_at ? "bg-transparent ring-1 ring-slate-300" : isUrgent(n) ? "bg-rose-500" : "bg-indigo-500")}
                      aria-label={n.read_at ? "Read" : "Unread"}
                    />
                    <span className="min-w-0 flex-1">
                      <span className={cx("block text-sm", n.read_at ? "text-slate-600" : "font-medium text-slate-900")}>{n.title}</span>
                      {n.body && <span className="mt-0.5 block truncate text-xs text-slate-500">{n.body}</span>}
                      <span className="mt-0.5 block text-xs text-slate-500">{timeAgo(n.created_at)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Popover>
  );
}
