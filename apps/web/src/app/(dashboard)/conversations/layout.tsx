"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { AiBadge, Avatar, Pill } from "@/components/ui/data";
import { ChatIcon } from "@/components/ui/icons";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, cx } from "@/components/ui/primitives";
import { useConversations } from "@/lib/api/hooks";
import { formatPhone, timeAgo } from "@/lib/format";

/** Three panes on desktop (list, chat, lead intelligence). On phones the list and the chat are separate full screens. */
export default function ConversationsLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const activeId = pathname.split("/")[2]; // /conversations/<id>
  const { data, error, isLoading, mutate } = useConversations();

  return (
    <>
      <div className={cx(activeId && "hidden md:block")}>
        <PageHeader title="Conversations" description="Chats with customers who missed a call. See who is handling each one." />
      </div>
      <div className="flex h-[calc(100dvh-13rem)] min-h-[28rem] overflow-hidden rounded-xl border border-line bg-white shadow-card md:h-[calc(100dvh-15rem)]">
        <aside
          className={cx("w-full shrink-0 overflow-y-auto border-line md:block md:w-[300px] md:border-r xl:w-[320px]", activeId ? "hidden" : "block")}
          aria-label="Conversation list"
        >
          {isLoading ? (
            <div className="px-4"><LoadingBlock rows={6} /></div>
          ) : error ? (
            <ErrorState error={error} onRetry={() => mutate()} />
          ) : !data || data.items.length === 0 ? (
            <EmptyState icon={<ChatIcon className="h-6 w-6" />} title="No conversations yet" description="Customer conversations will appear here once a missed-call customer is messaged." />
          ) : (
            <ul>
              {data.items.map((c) => {
                const name = c.lead.customer_name || c.customer.name || formatPhone(c.customer.phone);
                const human = !c.ai_enabled || c.needs_human;
                return (
                  <li key={c.id} className="border-b border-line last:border-0">
                    <Link
                      href={`/conversations/${c.id}`}
                      aria-current={c.id === activeId ? "page" : undefined}
                      className={cx("relative flex gap-3 px-4 py-3.5 transition-colors hover:bg-slate-50", c.id === activeId && "bg-indigo-50 [&_.text-slate-500]:text-slate-600")}
                    >
                      {c.id === activeId && <span className="absolute inset-y-0 left-0 w-0.5 bg-indigo-600" aria-hidden="true" />}
                      <Avatar name={name} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <p className={cx("truncate text-sm text-slate-900", c.unread_count > 0 ? "font-semibold" : "font-medium")}>{name}</p>
                          <span className="shrink-0 text-xs text-slate-500">{timeAgo(c.last_message_at)}</span>
                        </div>
                        <div className="mt-0.5 flex items-center justify-between gap-2">
                          <p className={cx("truncate text-xs", c.unread_count > 0 ? "text-slate-700" : "text-slate-500")}>{c.last_message_preview ?? "No messages yet"}</p>
                          {c.unread_count > 0 && <span className="tnum rounded-full bg-indigo-600 px-1.5 text-[11px] font-semibold text-white" aria-label={`${c.unread_count} unread`}>{c.unread_count}</span>}
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          {c.needs_human ? <Pill tone="warning">Needs a person</Pill> : human ? <Pill tone="neutral">You&apos;re handling</Pill> : <AiBadge label="AI handling" />}
                          {c.lead.urgency === "emergency" && <Pill tone="danger">Urgent</Pill>}
                        </div>
                      </div>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>
        <section className={cx("min-h-0 min-w-0 flex-1 flex-col md:flex", activeId ? "flex" : "hidden")}>{children}</section>
      </div>
    </>
  );
}
