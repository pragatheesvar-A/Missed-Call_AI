"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { useSWRConfig } from "swr";
import { useNow } from "@/hooks/use-now";
import { AssistantBanner, SimulateCustomerReply, TakeOverButton } from "@/components/conversations/assistant-controls";
import { ReplyComposer } from "@/components/conversations/reply-composer";
import { DeliveryStatus } from "@/components/conversations/delivery-status";
import { AiBadge, Avatar, LiveDot, Pill, ScoreRing, TypingDots, scoreTone } from "@/components/ui/data";
import { CheckIcon, ChevronLeftIcon, SparkleIcon } from "@/components/ui/icons";
import { ErrorState, LoadingBlock, Skeleton, cx, linkButton } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/status-badge";
import { apiFetch, ApiError } from "@/lib/api/client";
import { useAppointments, useConversation, useLead, useMessages } from "@/lib/api/hooks";
import type { Lead, Message } from "@/lib/api/types";
import { formatDateTime, formatInZone, formatPhone } from "@/lib/format";

const SENDER_LABEL: Record<Message["sender_type"], string> = { customer: "Customer", ai: "AI assistant", owner: "You", system: "System" };

export default function ConversationPage() {
  const { id } = useParams<{ id: string }>();
  const { mutate } = useSWRConfig();
  const { data: conversation, error, isLoading } = useConversation(id);
  const { data: messages, error: messagesError, mutate: reloadMessages } = useMessages(id);
  const { data: lead } = useLead(conversation?.lead_id);
  const bottomRef = useRef<HTMLDivElement>(null);
  const now = useNow(5_000);
  const unread = conversation?.unread_count ?? 0;

  // Opening a conversation marks it read.
  useEffect(() => {
    if (!id || unread === 0) return;
    void apiFetch(`/conversations/${id}/read`, { method: "POST" })
      .then(() => mutate((key) => Array.isArray(key) && ["/conversations", "/dashboard/summary", `/conversations/${id}`].includes(key[0] as string)))
      .catch(() => undefined); // best effort: a failed mark-read must not break the thread
  }, [id, unread, mutate]);

  const messageCount = messages?.length ?? 0;
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: "end" });
  }, [messageCount, id]);

  if (isLoading) return <div className="p-6"><LoadingBlock rows={5} /></div>;
  if (error instanceof ApiError && error.status === 404) {
    return <div className="p-8 text-center text-sm text-slate-500">Conversation not found.</div>;
  }
  if (error || !conversation) return <ErrorState error={error} />;

  const name = conversation.lead.customer_name || conversation.customer.name || formatPhone(conversation.customer.phone);
  const humanHandling = !conversation.ai_enabled || conversation.needs_human;
  const last = messages?.[messages.length - 1];
  // "Thinking" only while it is plausibly true: the customer spoke last, very recently, and the assistant is on.
  const aiThinking =
    !humanHandling && !!last && last.direction === "inbound" && now - new Date(last.created_at).getTime() < 45_000;

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-line px-4 py-3">
          <Link href="/conversations" className="-ml-1 flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 md:hidden" aria-label="Back to conversations">
            <ChevronLeftIcon />
          </Link>
          <Avatar name={name} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-slate-900">{name}</p>
            <p className="flex items-center gap-1.5 truncate text-xs text-slate-500">
              {humanHandling ? (
                <><LiveDot tone="warning" /> {conversation.needs_human ? "Waiting for a person" : "You're handling this conversation"}</>
              ) : (
                <><LiveDot tone="ai" pulse /> <span className="text-violet-700">AI handling conversation</span></>
              )}
              <span className="hidden sm:inline">· {formatPhone(conversation.customer.phone)}</span>
            </p>
          </div>
          <TakeOverButton conversation={conversation} />
          <span className="hidden sm:block xl:hidden"><Link href={`/leads/${conversation.lead_id}`} className={linkButton("ghost")}>Lead</Link></span>
        </header>
        <AssistantBanner conversation={conversation} />

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto bg-slate-50/70 px-4 py-5 sm:px-6" role="region" tabIndex={0} aria-label="Messages">
          {messagesError ? (
            <ErrorState error={messagesError} onRetry={() => reloadMessages()} />
          ) : !messages ? (
            <div className="space-y-4"><Skeleton className="h-14 w-2/3" /><Skeleton className="ml-auto h-16 w-3/5" /><Skeleton className="h-12 w-1/2" /></div>
          ) : messages.length === 0 ? (
            <p className="py-10 text-center text-sm text-slate-500">No messages yet.</p>
          ) : (
            messages.map((m) => <Bubble key={m.id} m={m} />)
          )}
          {aiThinking && (
            <div className="flex justify-end"><div className="rounded-2xl border border-violet-100 bg-white px-3.5 py-2.5 shadow-card"><TypingDots /></div></div>
          )}
          <div ref={bottomRef} />
        </div>

        <ReplyComposer conversation={conversation} />
        <SimulateCustomerReply conversationId={id} />
        <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-line bg-white px-4 py-3 text-xs text-slate-500">
          <span>{humanHandling ? "You are in control. The assistant will not reply." : "The assistant replies automatically. Take over any time."}</span>
        </footer>
      </div>

      <IntelligencePanel lead={lead} conversationId={id} timezone="" aiOn={!humanHandling} />
    </div>
  );
}

function Bubble({ m }: { m: Message }) {
  const isAi = m.sender_type === "ai";
  const isOwner = m.sender_type === "owner";
  const outbound = m.direction === "outbound";
  return (
    <div className={cx("flex animate-fade-up", outbound ? "justify-end" : "justify-start")}>
      <div
        className={cx(
          "max-w-[88%] rounded-2xl px-4 py-3 text-sm transition-all sm:max-w-[75%]",
          isOwner
            ? "rounded-br-sm bg-gradient-to-r from-indigo-600 to-indigo-700 text-white shadow-md"
            : isAi
            ? "rounded-br-sm border border-violet-200/90 bg-white text-slate-900 shadow-[0_2px_12px_-3px_rgba(124,58,237,0.14)]"
            : outbound
            ? "bg-slate-200 text-slate-800"
            : "rounded-bl-sm bg-white text-slate-900 ring-1 ring-line shadow-sm",
        )}
      >
        <p
          className={cx(
            "mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold tracking-wide",
            isOwner ? "text-indigo-100" : isAi ? "text-violet-700" : "text-slate-500",
          )}
        >
          {isAi && (
            <span className="flex h-4 w-4 items-center justify-center rounded-full bg-violet-100 text-violet-700">
              <SparkleIcon className="h-2.5 w-2.5" />
            </span>
          )}
          {SENDER_LABEL[m.sender_type]}
        </p>
        <p className="whitespace-pre-wrap break-words leading-relaxed text-sm font-normal">{m.body}</p>
        <div className="mt-2 flex items-center justify-between gap-3">
          <p className={cx("tnum text-[11px]", isOwner ? "text-indigo-200" : "text-slate-400")}>
            {formatDateTime(m.created_at)}
          </p>
          <DeliveryStatus message={m} onDark={isOwner} />
        </div>
      </div>
    </div>
  );
}

function Fact({ done, label, value }: { done: boolean; label: string; value: string | null }) {
  return (
    <li className="flex items-start gap-2.5 text-sm">
      <span className={cx("mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full", done ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-300")}>
        {done ? <CheckIcon className="h-3 w-3" /> : <span className="h-1 w-1 rounded-full bg-slate-300" />}
      </span>
      <span className="min-w-0">
        <span className={done ? "text-slate-900" : "text-slate-500"}>{label}</span>
        {value && <span className="block truncate text-xs text-slate-500">{value}</span>}
      </span>
    </li>
  );
}

/** Right-hand "lead intelligence": what the assistant has collected so far, the score and the appointment. */
function IntelligencePanel({ lead, conversationId, aiOn }: { lead: Lead | undefined; conversationId: string; timezone: string; aiOn: boolean }) {
  const appts = useAppointments({ lead_id: lead?.id, limit: 3, offset: 0 }, !!lead);
  const next = appts.data?.items.find((a) => ["requested", "pending", "confirmed"].includes(a.status));
  return (
    <aside className="hidden w-[300px] shrink-0 overflow-y-auto border-l border-line bg-white xl:block" aria-label="Lead intelligence">
      {!lead ? (
        <div className="space-y-4 p-5"><Skeleton className="h-16 w-full" /><Skeleton className="h-28 w-full" /></div>
      ) : (
        <div className="space-y-6 p-5">
          <div className="flex items-center gap-4">
            <ScoreRing score={lead.qualification_score} size={64} />
            <div>
              <StatusBadge status={lead.status} />
              <p className={cx("mt-1 text-xs font-medium", scoreTone(lead.qualification_score).text)}>{scoreTone(lead.qualification_score).label} lead</p>
            </div>
          </div>

          <section>
            <h2 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">AI extracted</h2>
            <ul className="space-y-2.5">
              <Fact done={!!lead.customer_name || !!lead.customer.name} label="Customer identified" value={lead.customer_name || lead.customer.name} />
              <Fact done={!!lead.service_type} label="Service identified" value={lead.service_type} />
              <Fact done={!!lead.location} label="Location identified" value={lead.location} />
              <Fact done={!!(lead.preferred_date || lead.preferred_time)} label="Preferred time identified" value={[lead.preferred_date, lead.preferred_time].filter(Boolean).join(" · ") || null} />
            </ul>
          </section>

          <section className="rounded-xl border border-violet-100 bg-violet-50/50 p-3.5">
            <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-700"><SparkleIcon className="h-3.5 w-3.5" /> AI summary</p>
            <p className="text-sm leading-relaxed text-slate-800">{lead.ai_summary || "Not enough information to summarise yet."}</p>
          </section>

          <section>
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Appointment</h2>
            {next ? (
              <div className="rounded-xl border border-line p-3">
                <p className="text-sm font-medium text-slate-900">{formatInZone(next.starts_at, next.timezone)}</p>
                <Pill tone={next.status === "confirmed" ? "success" : "warning"} className="mt-1.5">{next.status === "confirmed" ? "Confirmed" : "Awaiting confirmation"}</Pill>
              </div>
            ) : (
              <p className="text-sm text-slate-500">No appointment yet.</p>
            )}
          </section>

          <div className="flex items-center gap-2">
            {aiOn ? <AiBadge label="AI handling" /> : <Pill tone="warning">Human handling</Pill>}
          </div>
          <Link href={`/leads/${lead.id}`} className={cx(linkButton("secondary"), "w-full")} data-conversation={conversationId}>Open full lead</Link>
        </div>
      )}
    </aside>
  );
}
