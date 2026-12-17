"use client";

import Link from "next/link";
import { useMemo, useState, type ReactNode } from "react";
import { Avatar, KpiCard, LiveDot } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import { CalendarIcon, ChevronRightIcon, ClockIcon, PhoneIcon, SparkleIcon, TargetIcon, UsersIcon } from "@/components/ui/icons";
import { Card, EmptyState, ErrorState, LoadingBlock, PageHeader, linkButton } from "@/components/ui/primitives";
import { AiOutcomeBadge, StatusBadge, VoiceCallStatusBadge } from "@/components/ui/status-badge";
import { AiVoiceWaveform } from "@/components/ui/ai-voice-waveform";
import { AiThinkingState } from "@/components/ui/ai-thinking-state";
import { useVoiceCall, useVoiceCalls, useVoiceStatus } from "@/lib/api/hooks";
import type { Message, VoiceCall, VoiceCallDetail } from "@/lib/api/types";
import { formatDateTime, formatPhone, timeAgo, VOICE_CALL_STATUS_LABELS } from "@/lib/format";
import { formatDuration } from "@/lib/insights";

const PAGE_SIZE = 25;

export default function AiVoicePage() {
  const [offset, setOffset] = useState(0);
  const calls = useVoiceCalls(PAGE_SIZE, offset);
  const status = useVoiceStatus();
  const [openId, setOpenId] = useState<string | null>(null);

  const items = useMemo(() => calls.data?.items ?? [], [calls.data]);
  const kpis = useMemo(() => {
    if (items.length === 0) return null;
    const completed = items.filter((c) => c.status === "completed" || c.status === "transferred").length;
    const transfers = items.filter((c) => c.human_transfer).length;
    const qualified = items.filter((c) => c.ai_outcome === "qualified" || c.ai_outcome === "appointment").length;
    const appointments = items.filter((c) => c.appointment_outcome && ["confirmed", "requested", "pending"].includes(c.appointment_outcome)).length;
    const durations = items.map((c) => c.duration_seconds).filter((d) => d > 0);
    const avgDuration = durations.length ? Math.round(durations.reduce((a, b) => a + b, 0) / durations.length) : null;
    return { total: items.length, completed, transfers, qualified, appointments, avgDuration };
  }, [items]);

  const open = items.find((c) => c.id === openId) ?? null;
  const activeCall = items.find((c) => c.status === "ringing" || c.status === "in_progress");

  return (
    <>
      <PageHeader
        title="AI Voice Calls"
        description="Monitor & control live conversations handled by your AI receptionist."
        actions={
          status.data && !status.data.active ? (
            <Link href="/settings" className={linkButton("secondary")}>
              {status.data.configured ? "Turn on AI assistant" : "Complete setup"}
            </Link>
          ) : undefined
        }
      />

      {status.data && !status.data.active && (
        <Card className="mb-6 border-amber-200 bg-amber-50/60">
          <p className="flex items-center gap-2 text-sm font-medium text-amber-800">
            <LiveDot tone="warning" />
            {status.data.reason === "no_voice_number" ? "No AI voice number is connected yet." : "The AI assistant is paused, so voice calls will not be answered."}
          </p>
        </Card>
      )}

      {/* Interactive AI Voice Activity & Waveform Visualizer */}
      <div className="mb-6">
        <AiVoiceWaveform initialState={activeCall ? "speaking" : "idle"} />
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Total AI Calls" value={kpis ? kpis.total : "Not enough data"} icon={<PhoneIcon className="h-4 w-4" />} hint="Most recent page" />
        <KpiCard label="Completed Calls" value={kpis ? kpis.completed : "Not enough data"} icon={<SparkleIcon className="h-4 w-4" />} tone="ai" />
        <KpiCard label="Human Transfers" value={kpis ? kpis.transfers : "Not enough data"} icon={<UsersIcon className="h-4 w-4" />} tone="warning" />
        <KpiCard label="Qualified Leads" value={kpis ? kpis.qualified : "Not enough data"} icon={<TargetIcon className="h-4 w-4" />} tone="success" />
        <KpiCard label="Appointments" value={kpis ? kpis.appointments : "Not enough data"} icon={<CalendarIcon className="h-4 w-4" />} tone="success" />
        <KpiCard label="Avg. Call Duration" value={kpis && kpis.avgDuration !== null ? formatDuration(kpis.avgDuration) : "Not enough data"} icon={<ClockIcon className="h-4 w-4" />} />
      </div>

      <Card className="[&>div]:!p-0">
        {calls.isLoading ? (
          <div className="px-5"><LoadingBlock rows={5} /></div>
        ) : calls.error ? (
          <ErrorState error={calls.error} onRetry={() => { void calls.mutate(); }} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<PhoneIcon className="h-6 w-6" />}
            title="No AI calls yet."
            description="Your AI receptionist hasn't handled a call yet. Once a customer calls your AI voice number, it will appear here."
            action={<Link href="/settings" className={linkButton("secondary")}>Set up AI Voice</Link>}
          />
        ) : (
          <>
            <ul className="divide-y divide-line">
              {items.map((call) => (
                <li key={call.id}>
                  <button type="button" onClick={() => setOpenId(call.id)} className="group flex w-full items-center gap-3 px-4 py-3.5 text-left transition-colors hover:bg-slate-50 sm:px-5" data-testid="voice-call-row">
                    <Avatar name={call.customer_name || call.phone || "Unknown caller"} ai={call.status === "in_progress"} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-900">{call.customer_name || (call.phone ? formatPhone(call.phone) : "Unknown caller")}</p>
                      <p className="truncate text-xs text-slate-500">
                        {call.phone ? formatPhone(call.phone) : "Number hidden"}
                        {call.intent ? ` · ${call.intent.replace(/_/g, " ")}` : ""}
                      </p>
                    </div>
                    <div className="hidden w-28 sm:block"><VoiceCallStatusBadge status={call.status} /></div>
                    <div className="tnum hidden w-24 text-sm text-slate-600 md:block">{formatDuration(call.duration_seconds || null)}</div>
                    <div className="hidden w-32 lg:block"><AiOutcomeBadge outcome={call.ai_outcome} /></div>
                    <div className="hidden w-32 text-xs text-slate-500 xl:block">{timeAgo(call.started_at)}</div>
                    <ChevronRightIcon className="h-4 w-4 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-slate-500" />
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex items-center justify-between border-t border-line px-5 py-3 text-xs text-slate-500">
              <span aria-live="polite">
                {calls.data?.total ?? items.length} call{(calls.data?.total ?? items.length) === 1 ? "" : "s"} total
              </span>
              <div className="flex gap-3">
                <button type="button" className="font-medium text-indigo-600 disabled:pointer-events-none disabled:text-slate-300" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                  Previous
                </button>
                <button type="button" className="font-medium text-indigo-600 disabled:pointer-events-none disabled:text-slate-300" disabled={(calls.data?.total ?? 0) <= offset + PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </Card>

      <CallDrawer callId={open?.id ?? null} row={open} onClose={() => setOpenId(null)} />
    </>
  );
}

function CallDrawer({ callId, row, onClose }: { callId: string | null; row: VoiceCall | null; onClose: () => void }) {
  const detail = useVoiceCall(callId ?? undefined);
  const name = row?.customer_name || (row?.phone ? formatPhone(row.phone) : "Unknown caller");

  return (
    <Drawer open={!!callId} onClose={onClose} title={name} subtitle={row ? `${VOICE_CALL_STATUS_LABELS[row.status] ?? row.status} · ${timeAgo(row.started_at)}` : undefined}>
      {!callId ? null : detail.isLoading || !detail.data ? (
        <div className="py-6 text-center">
          <AiThinkingState phase="processing" customMessage="Retrieving call recording & AI transcript..." />
          <div className="mt-4"><LoadingBlock rows={3} /></div>
        </div>
      ) : detail.error ? (
        <ErrorState error={detail.error} onRetry={() => detail.mutate()} />
      ) : (
        <div className="space-y-6">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-4 text-sm">
            <Info label="Customer">{detail.data.customer_name || "Not yet known"}</Info>
            <Info label="Phone">{detail.data.phone ? formatPhone(detail.data.phone) : "Number hidden"}</Info>
            <Info label="Call duration">{formatDuration(detail.data.duration_seconds || null)}</Info>
            <Info label="Call status"><VoiceCallStatusBadge status={detail.data.status} /></Info>
            <Info label="Intent">{detail.data.intent ? detail.data.intent.replace(/_/g, " ") : "Not yet known"}</Info>
            <Info label="Lead status">{detail.data.lead_status ? <StatusBadge status={detail.data.lead_status} /> : "No lead"}</Info>
            <Info label="Appointment">{detail.data.appointment_outcome && detail.data.appointment_outcome !== "none" ? detail.data.appointment_outcome : "None"}</Info>
            <Info label="AI outcome"><AiOutcomeBadge outcome={detail.data.ai_outcome} /></Info>
            <Info label="Human handoff">{detail.data.human_transfer ? "Transferred" : "Not needed"}</Info>
            <Info label="Time">{formatDateTime(detail.data.started_at)}</Info>
          </dl>

          <ExtractedInfo call={detail.data} />

          <section>
            <h3 className="mb-2 text-sm font-semibold text-slate-900">Transcript</h3>
            <Transcript messages={detail.data.messages} />
          </section>

          <div className="flex flex-wrap gap-2">
            {detail.data.lead_id && <Link href={`/leads/${detail.data.lead_id}`} className={linkButton("secondary")}>Open lead</Link>}
            {detail.data.conversation_id && <Link href={`/conversations/${detail.data.conversation_id}`} className={linkButton("ghost")}>Open conversation</Link>}
          </div>
        </div>
      )}
    </Drawer>
  );
}

function Info({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wider text-slate-400">{label}</dt>
      <dd className="mt-0.5 text-sm text-slate-800">{children}</dd>
    </div>
  );
}

function Field({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="flex items-start justify-between gap-3 text-sm">
      <span className="text-slate-500">{label}</span>
      {value ? (
        <span className="flex items-center gap-1.5 text-right font-medium text-slate-900">
          <span aria-hidden="true" className="text-emerald-600">✓</span> {value}
        </span>
      ) : (
        <span className="text-slate-400">— Not provided</span>
      )}
    </div>
  );
}

function ExtractedInfo({ call }: { call: VoiceCallDetail }) {
  return (
    <section className="rounded-xl border border-violet-100 bg-violet-50/40 p-4">
      <p className="mb-3 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-700">
        <SparkleIcon className="h-3.5 w-3.5" /> Extracted information
      </p>
      <div className="space-y-2.5">
        <Field label="Customer" value={call.customer_name} />
        <Field label="Service" value={call.intent ? call.intent.replace(/_/g, " ") : null} />
        <Field label="Location" value={call.location} />
        <Field label="Preferred date" value={call.preferred_date} />
        <Field label="Preferred time" value={call.preferred_time} />
        <Field label="Urgency" value={call.urgency} />
      </div>
    </section>
  );
}

const SENDER_STYLE: Record<Message["sender_type"], string> = {
  customer: "bg-white text-slate-900 ring-1 ring-line rounded-bl-md",
  ai: "border border-violet-100 bg-white text-slate-900 rounded-br-md ml-auto",
  owner: "bg-indigo-600 text-white rounded-br-md ml-auto",
  system: "bg-slate-100 text-slate-600 text-xs mx-auto text-center",
};
const SENDER_LABEL: Record<Message["sender_type"], string> = { customer: "Customer", ai: "AI Assistant", owner: "You", system: "System" };

function Transcript({ messages }: { messages: Message[] }) {
  if (messages.length === 0) {
    return <p className="py-6 text-center text-sm text-slate-500">No transcript yet.</p>;
  }
  return (
    <ol className="space-y-3">
      {messages.map((m) => (
        <li key={m.id} className={m.sender_type === "system" ? "flex justify-center" : "flex"}>
          <div className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-sm shadow-card ${SENDER_STYLE[m.sender_type]}`}>
            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider opacity-70">{SENDER_LABEL[m.sender_type]}</p>
            <p className="whitespace-pre-wrap">{m.body}</p>
            <p className="mt-1 text-[10px] opacity-60">{formatDateTime(m.created_at)}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
