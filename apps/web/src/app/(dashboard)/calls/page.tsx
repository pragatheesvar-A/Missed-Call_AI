"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { SimulateMissedCallButton } from "@/components/dev-tools";
import { Avatar, Pill, Segmented } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import { ChevronRightIcon, PhoneMissedIcon, SearchIcon, SparkleIcon } from "@/components/ui/icons";
import { Card, EmptyState, ErrorState, Input, LoadingBlock, PageHeader, linkButton } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/status-badge";
import { useNow } from "@/hooks/use-now";
import { useMissedCalls, useRecentLeads } from "@/lib/api/hooks";
import type { Lead } from "@/lib/api/types";
import { CALL_STATUS_LABELS, followupLabel, formatDateTime, formatPhone, leadName, timeAgo } from "@/lib/format";
import { formatDuration, inRange, missedEvents, RANGE_LABELS, rangeFor, type MissedEvent, type RangeKey } from "@/lib/insights";

const followupTone = (code: string | null) =>
  code === "queued" ? "ai" : code === "existing_conversation" ? "brand" : code ? "warning" : "neutral";
const followupShort = (code: string | null) =>
  code === "queued" ? "AI follow-up sent" : code === "existing_conversation" ? "Already chatting" : code ? "Not sent" : "No follow-up yet";

const time = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true });

type RecoveryState = "Missed" | "Contacted" | "Responded" | "Qualified" | "Booked" | "Recovered" | "Unresponsive";

function getRecoveryState(e: MissedEvent, lead?: Lead): { label: RecoveryState; tone: "neutral" | "brand" | "ai" | "success" | "warning" } {
  if (lead?.status === "booked") return { label: "Booked", tone: "success" };
  if (lead?.status === "qualified") return { label: "Qualified", tone: "success" };
  if (lead?.status === "unresponsive" || lead?.status === "lost") return { label: "Unresponsive", tone: "warning" };
  if (lead?.status === "engaged" || lead?.conversation_id) return { label: "Responded", tone: "ai" };
  if (e.followup === "queued" || lead?.status === "contacted") return { label: "Contacted", tone: "brand" };
  if (lead) return { label: "Recovered", tone: "success" };
  return { label: "Missed", tone: "neutral" };
}

export default function MissedCallsPage() {
  const calls = useMissedCalls();
  const leads = useRecentLeads();
  const now = useNow();
  const [range, setRange] = useState<RangeKey>("7d");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);

  const leadById = useMemo(() => new Map((leads.data?.items ?? []).map((l) => [l.id, l])), [leads.data]);
  const all = useMemo(() => missedEvents(calls.data?.items ?? [], leads.data?.items ?? []), [calls.data, leads.data]);
  const rows = useMemo(() => {
    const r = rangeFor(range, now, custom);
    const q = search.trim().toLowerCase();
    return all.filter((e) => {
      if (!inRange(e.at, r)) return false;
      if (!q) return true;
      const lead = e.leadId ? leadById.get(e.leadId) : undefined;
      return `${lead ? leadName(lead) : ""} ${e.phone ?? ""} ${lead?.service_type ?? ""}`.toLowerCase().includes(q);
    });
  }, [all, range, custom, search, leadById, now]);
  const open = all.find((e) => e.id === openId) ?? null;

  return (
    <>
      <PageHeader title="Missed calls" description="See every missed call and what happened next." actions={<SimulateMissedCallButton />} />

      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <Segmented label="Time range" value={range} onChange={setRange} options={(Object.keys(RANGE_LABELS) as RangeKey[]).map((k) => ({ value: k, label: RANGE_LABELS[k] }))} />
          {range === "custom" && (
            <div className="flex items-center gap-2">
              <Input type="date" aria-label="From date" value={custom.from} onChange={(e) => setCustom({ ...custom, from: e.target.value })} className="w-40" />
              <span className="text-sm text-slate-500">to</span>
              <Input type="date" aria-label="To date" value={custom.to} onChange={(e) => setCustom({ ...custom, to: e.target.value })} className="w-40" />
            </div>
          )}
        </div>
        <div className="relative w-full lg:max-w-xs">
          <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <Input type="search" aria-label="Search missed calls" placeholder="Search name, phone or service" value={search} onChange={(e) => setSearch(e.target.value)} maxLength={100} className="pl-9" />
        </div>
      </div>

      <Card className="[&>div]:!p-0">
        {calls.isLoading || leads.isLoading ? (
          <div className="px-5"><LoadingBlock rows={5} /></div>
        ) : calls.error || leads.error ? (
          <ErrorState error={calls.error ?? leads.error} onRetry={() => { void calls.mutate(); void leads.mutate(); }} />
        ) : rows.length === 0 ? (
          all.length === 0 ? (
            <EmptyState
              icon={<PhoneMissedIcon className="h-6 w-6" />}
              title="You're all caught up."
              description="Missed calls will appear here the moment one happens, along with what MissedCall AI did about it."
              action={<Link href="/settings" className={linkButton("secondary")}>Check phone setup</Link>}
            />
          ) : (
            <EmptyState title="No missed calls in this period" description="Try a wider time range or a different search." />
          )
        ) : (
          <>
            <ul className="divide-y divide-line">
              {rows.map((e) => {
                const lead = e.leadId ? leadById.get(e.leadId) : undefined;
                const name = lead ? leadName(lead) : e.phone ? formatPhone(e.phone) : "Unknown caller";
                const rec = getRecoveryState(e, lead);
                return (
                  <li key={e.id}>
                    <button type="button" onClick={() => setOpenId(e.id)} className="group flex w-full items-center gap-3 px-4 py-3.5 text-left transition-colors hover:bg-slate-50 sm:px-5">
                      <Avatar name={name} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <p className="truncate text-sm font-semibold text-slate-900">{name}</p>
                          <Pill tone={rec.tone} className="hidden sm:inline-flex">{rec.label}</Pill>
                        </div>
                        <p className="truncate text-xs text-slate-500">
                          {e.phone ? formatPhone(e.phone) : "Number hidden"}
                          {lead?.service_type ? ` · ${lead.service_type}` : ""}
                        </p>
                      </div>
                      <div className="hidden w-36 md:block">
                        <p className="tnum text-sm text-slate-700">Missed {time(e.at)}</p>
                        <p className="text-xs text-slate-500">{timeAgo(e.at)}</p>
                      </div>
                      <div className="hidden w-40 lg:block"><Pill tone={followupTone(e.followup)}>{followupShort(e.followup)}</Pill></div>
                      <div className="hidden w-28 sm:block">{lead ? <StatusBadge status={lead.status} /> : <span className="text-xs text-slate-400">No lead</span>}</div>
                      <ChevronRightIcon className="h-4 w-4 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-slate-500" />
                    </button>
                  </li>
                );
              })}
            </ul>
            <p className="border-t border-line px-5 py-3 text-xs text-slate-500" aria-live="polite">
              {rows.length} missed call{rows.length === 1 ? "" : "s"} shown
            </p>
          </>
        )}
      </Card>

      <CallDrawer event={open} lead={open?.leadId ? leadById.get(open.leadId) : undefined} onClose={() => setOpenId(null)} />
    </>
  );
}

function CallDrawer({ event, lead, onClose }: { event: MissedEvent | null; lead?: Lead; onClose: () => void }) {
  const name = lead ? leadName(lead) : event?.phone ? formatPhone(event.phone) : "Unknown caller";
  return (
    <Drawer
      open={!!event}
      onClose={onClose}
      title={name}
      subtitle={event ? `Missed ${formatDateTime(event.at)}` : undefined}
      footer={
        event?.leadId && (
          <div className="flex flex-wrap gap-2">
            <Link href={`/leads/${event.leadId}`} className={linkButton("primary")}>Open lead</Link>
            {lead?.conversation_id && <Link href={`/conversations/${lead.conversation_id}`} className={linkButton("secondary")}>Open conversation</Link>}
          </div>
        )
      }
    >
      {event && (
        <div className="space-y-6">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-4 text-sm">
            <Info label="Caller">{event.phone ? formatPhone(event.phone) : "Number hidden"}</Info>
            <Info label="Call status">{CALL_STATUS_LABELS[event.callStatus] ?? event.callStatus}</Info>
            <Info label="Time">{formatDateTime(event.at)}</Info>
            <Info label="Duration">{formatDuration(event.durationSeconds)}</Info>
            <Info label="Service">{lead?.service_type || "Not yet known"}</Info>
            <Info label="Location">{lead?.location || "Not yet known"}</Info>
          </dl>

          <section className="rounded-xl border border-violet-100 bg-violet-50/50 p-4">
            <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-700">
              <SparkleIcon className="h-3.5 w-3.5" /> What MissedCall AI did
            </p>
            <p className="text-sm text-slate-800">{event.followup ? followupLabel(event.followup) : "No follow-up has been sent yet."}</p>
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold text-slate-900">Lead</h3>
            {lead ? (
              <div className="flex items-center justify-between gap-3 rounded-xl border border-line p-3.5">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-900">{leadName(lead)}</p>
                  {lead.ai_summary && <p className="mt-0.5 line-clamp-2 text-xs text-slate-500">{lead.ai_summary}</p>}
                </div>
                <StatusBadge status={lead.status} />
              </div>
            ) : (
              <p className="text-sm text-slate-500">No lead was created for this call.</p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-slate-900">{children}</dd>
    </div>
  );
}
