"use client";

import { useMemo, useState } from "react";
import { useNow } from "@/hooks/use-now";
import { MissedHoursCard } from "@/components/dashboard/missed-hours";
import { KpiCard, Segmented } from "@/components/ui/data";
import { CalendarIcon, ChartIcon, ClockIcon, PhoneIcon, PhoneMissedIcon, SparkleIcon, TargetIcon, TrendUpIcon, UsersIcon } from "@/components/ui/icons";
import { Card, EmptyState, ErrorState, LoadingBlock, PageHeader, cx } from "@/components/ui/primitives";
import { useAppointments, useMissedCalls, useRecentLeads, useVoiceAnalytics } from "@/lib/api/hooks";
import { AI_OUTCOME_LABELS, SOURCE_LABELS } from "@/lib/format";
import { avgResponseSeconds, countBy, dailyCounts, formatDuration, funnel, inRange, isQualified, missedEvents, rangeFor, recoveryRate } from "@/lib/insights";

type Span = "7d" | "30d";

function HBars({ rows, tone = "bg-indigo-500" }: { rows: { label: string; count: number }[]; tone?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  if (rows.length === 0) return <p className="py-6 text-center text-sm text-slate-500">No data in this period yet.</p>;
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label} className="text-sm">
          <div className="mb-1 flex justify-between gap-3">
            <span className="truncate text-slate-700">{r.label}</span>
            <span className="tnum font-medium text-slate-900">{r.count}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
            <div className={cx("h-2 rounded-full transition-[width] duration-700", tone)} style={{ width: `${(r.count / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function Columns({ data }: { data: { day: number; count: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  const every = data.length > 14 ? 5 : 1;
  return (
    <div>
      <div className="flex h-40 items-end gap-1 sm:gap-1.5" role="img" aria-label={`Missed calls per day: ${data.map((d) => d.count).join(", ")}`}>
        {data.map((d) => (
          <div key={d.day} className="group relative flex h-full flex-1 items-end">
            <div className={cx("w-full rounded-t-md transition-[height] duration-700", d.count ? "bg-indigo-500 group-hover:bg-indigo-600" : "bg-slate-100")} style={{ height: `${d.count ? Math.max(6, (d.count / max) * 100) : 3}%` }} />
            <span className="pointer-events-none absolute -top-6 left-1/2 -translate-x-1/2 rounded bg-ink px-1.5 py-0.5 text-[11px] text-white opacity-0 transition group-hover:opacity-100">{d.count}</span>
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-1 sm:gap-1.5">
        {data.map((d, i) => (
          <span key={d.day} className="tnum flex-1 text-center text-[10px] text-slate-500">
            {i % every === 0 ? new Date(d.day).toLocaleDateString("en-IN", { day: "numeric", month: data.length > 14 ? "short" : undefined }) : ""}
          </span>
        ))}
      </div>
    </div>
  );
}

function VoiceAnalyticsSection({ days }: { days: number }) {
  const voice = useVoiceAnalytics(days);

  if (voice.isLoading) return <Card title="Voice"><LoadingBlock rows={3} /></Card>;
  if (voice.error) return <Card title="Voice"><ErrorState error={voice.error} onRetry={() => voice.mutate()} /></Card>;
  const data = voice.data;
  if (!data || data.total_calls === 0) {
    return (
      <Card title="Voice">
        <EmptyState icon={<PhoneIcon className="h-6 w-6" />} title="No AI voice calls in this period" description="Once your AI receptionist answers a call, its numbers will show up here." />
      </Card>
    );
  }

  const outcomeRows = (Object.keys(data.outcomes) as (keyof typeof data.outcomes)[])
    .map((k) => ({ label: AI_OUTCOME_LABELS[k] ?? k, count: data.outcomes[k] }))
    .filter((r) => r.count > 0);

  return (
    <div className="space-y-6">
      <h2 className="text-sm font-semibold tracking-tight text-slate-900">Voice</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <KpiCard label="AI calls" value={data.total_calls} icon={<PhoneIcon className="h-4 w-4" />} />
        <KpiCard label="Completed" value={data.completed_calls} icon={<SparkleIcon className="h-4 w-4" />} tone="ai" />
        <KpiCard label="Human transfers" value={data.human_transfers} icon={<UsersIcon className="h-4 w-4" />} tone="warning" />
        <KpiCard label="Qualified leads" value={data.qualified_leads} icon={<TargetIcon className="h-4 w-4" />} tone="success" />
        <KpiCard label="Failed calls" value={data.failed_calls} icon={<PhoneMissedIcon className="h-4 w-4" />} />
        <KpiCard label="Appointments" value={data.appointments} icon={<CalendarIcon className="h-4 w-4" />} tone="success" />
        <KpiCard label="Avg. duration" value={data.avg_duration_seconds === null ? "—" : `${Math.round(data.avg_duration_seconds)}s`} icon={<ClockIcon className="h-4 w-4" />} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="AI calls over time">
          {data.calls_per_day.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-500">Not enough data yet.</p>
          ) : (
            <Columns data={data.calls_per_day.map((d) => ({ day: new Date(d.day).getTime(), count: d.count }))} />
          )}
        </Card>
        <Card title="Call outcomes" description="Qualified / not qualified / human handoff / appointment / follow-up needed.">
          {outcomeRows.length === 0 ? <p className="py-6 text-center text-sm text-slate-500">Not enough data yet.</p> : <HBars rows={outcomeRows} tone="bg-violet-500" />}
        </Card>
      </div>
    </div>
  );
}

export default function AnalyticsPage() {
  const [span, setSpan] = useState<Span>("30d");
  const calls = useMissedCalls();
  const leads = useRecentLeads();
  const appts = useAppointments({ limit: 100, offset: 0 });
  const now = useNow();

  const view = useMemo(() => {
    const r = rangeFor(span, now);
    const days = span === "7d" ? 7 : 30;
    const allLeads = leads.data?.items ?? [];
    const missed = missedEvents(calls.data?.items ?? [], allLeads).filter((m) => inRange(m.at, r));
    const ls = allLeads.filter((l) => inRange(l.created_at, r));
    const ap = (appts.data?.items ?? []).filter((a) => inRange(a.starts_at, r) && a.status !== "cancelled" && a.status !== "failed");
    const fromCalls = ls.filter((l) => l.source === "missed_call");
    return {
      missed,
      ls,
      rate: recoveryRate(ls),
      response: avgResponseSeconds(ls),
      qualified: ls.filter(isQualified).length,
      appointments: ap,
      steps: funnel(ls),
      daily: dailyCounts(missed.map((m) => m.at), days, now),
      services: countBy(fromCalls, (l) => l.service_type).slice(0, 6),
      byService: countBy(ap, (a) => a.service_type).slice(0, 6),
      sources: countBy(ls, (l) => SOURCE_LABELS[l.source] ?? l.source),
    };
  }, [calls.data, leads.data, appts.data, span, now]);

  const loading = calls.isLoading || leads.isLoading;
  const error = calls.error || leads.error;
  const capped = (calls.data?.total ?? 0) > (calls.data?.items.length ?? 0) || (leads.data?.total ?? 0) > (leads.data?.items.length ?? 0);
  const top = Math.max(1, view.steps[0]?.count ?? 0);

  return (
    <>
      <PageHeader
        title="Analytics"
        description="How well missed calls are turning into customers."
        actions={<Segmented label="Period" value={span} onChange={setSpan} options={[{ value: "7d", label: "7 days" }, { value: "30d", label: "30 days" }]} />}
      />
      {loading ? (
        <Card><LoadingBlock rows={5} /></Card>
      ) : error ? (
        <Card><ErrorState error={error} onRetry={() => { void calls.mutate(); void leads.mutate(); }} /></Card>
      ) : view.missed.length === 0 && view.ls.length === 0 ? (
        <Card><EmptyState icon={<ChartIcon className="h-6 w-6" />} title="Your results will appear here" description="Once missed calls start coming in, you'll see how many you recover and how fast." /></Card>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <KpiCard label="Missed calls" value={view.missed.length} icon={<PhoneMissedIcon className="h-4 w-4" />} hint={span === "7d" ? "Last 7 days" : "Last 30 days"} />
            <KpiCard label="Recovery rate" value={view.rate === null ? "—" : `${view.rate.toFixed(1)}%`} icon={<TargetIcon className="h-4 w-4" />} tone="ai" hint="Customers who replied" />
            <KpiCard label="Qualified leads" value={view.qualified} icon={<TrendUpIcon className="h-4 w-4" />} tone="success" hint="Meet your criteria" />
            <KpiCard label="Appointments" value={view.appointments.length} icon={<CalendarIcon className="h-4 w-4" />} tone="warning" hint="Requested or booked" />
            <KpiCard label="Avg. response time" value={view.response === null ? "—" : formatDuration(view.response)} icon={<ClockIcon className="h-4 w-4" />} hint="To first message" />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Missed calls per day"><Columns data={view.daily} /></Card>
            <Card title="Lead funnel" description="Each step is a subset of the one above.">
              <ul className="space-y-3.5">
                {view.steps.map((s, i) => (
                  <li key={s.key} className="text-sm">
                    <div className="mb-1 flex justify-between gap-3">
                      <span className="text-slate-700">{s.label}</span>
                      <span className="tnum font-medium text-slate-900">
                        {s.count}
                        {i > 0 && top > 0 && <span className="ml-1.5 text-xs font-normal text-slate-500">{Math.round((s.count / top) * 100)}%</span>}
                      </span>
                    </div>
                    <div className="h-2.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                      <div className={cx("h-2.5 rounded-full transition-[width] duration-700", i === 1 || i === 2 ? "bg-violet-500" : "bg-indigo-500")} style={{ width: `${(s.count / top) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Requested services"><HBars rows={view.services} /></Card>
            <Card title="Appointments by service"><HBars rows={view.byService} tone="bg-emerald-500" /></Card>
            <Card title="Lead sources"><HBars rows={view.sources} tone="bg-violet-500" /></Card>
          </div>

          {capped && <p className="text-xs text-slate-500">Based on your most recent 100 calls and 100 leads.</p>}
        </div>
      )}
      <div className="mt-6">
        <VoiceAnalyticsSection days={span === "7d" ? 7 : 30} />
      </div>
      <div className="mt-6">
        <MissedHoursCard />
      </div>
    </>
  );
}
