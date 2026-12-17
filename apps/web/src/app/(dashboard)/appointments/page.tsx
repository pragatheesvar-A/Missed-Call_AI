"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useNow } from "@/hooks/use-now";
import { AppointmentActions } from "@/components/appointments/appointment-actions";
import { AppointmentStatusBadge } from "@/components/appointments/appointment-status-badge";
import { Segmented } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import { CalendarIcon, ChevronLeftIcon, ChevronRightIcon } from "@/components/ui/icons";
import { Button, Card, EmptyState, ErrorState, LoadingBlock, PageHeader, cx, linkButton } from "@/components/ui/primitives";
import { useAppointments, useLead } from "@/lib/api/hooks";
import type { Appointment, AppointmentStatus } from "@/lib/api/types";
import { APPOINTMENT_STATUS_LABELS, formatDateTime, formatPhone } from "@/lib/format";

type View = "day" | "week" | "month";
const DAY = 86_400_000;

const BAR: Record<AppointmentStatus, string> = {
  requested: "border-amber-500",
  pending: "border-sky-500",
  confirmed: "border-emerald-500",
  failed: "border-rose-500",
  cancelled: "border-slate-300",
  completed: "border-indigo-500",
  no_show: "border-slate-300",
};
const STATUS_TEXT: Record<AppointmentStatus, string> = {
  requested: "text-amber-700",
  pending: "text-sky-700",
  confirmed: "text-emerald-700",
  failed: "text-rose-700",
  cancelled: "text-slate-500",
  completed: "text-indigo-700",
  no_show: "text-slate-500",
};
const LEGEND: { status: AppointmentStatus; swatch: string }[] = [
  { status: "requested", swatch: "bg-amber-500" },
  { status: "confirmed", swatch: "bg-emerald-500" },
  { status: "completed", swatch: "bg-indigo-500" },
  { status: "cancelled", swatch: "bg-slate-300" },
];
/** A request whose time has already passed was never approved or declined: the owner still has to decide. */
const isOverdue = (a: Appointment, now: number) => a.status === "requested" && new Date(a.starts_at).getTime() < now;

/** The calendar date (YYYY-MM-DD) of an instant in a time zone. */
function dayKey(iso: string | number, tz: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));
  } catch {
    return new Date(iso).toISOString().slice(0, 10);
  }
}
const clock = (iso: string, tz: string) => {
  try {
    return new Intl.DateTimeFormat("en-IN", { timeZone: tz, hour: "numeric", minute: "2-digit", hour12: true }).format(new Date(iso));
  } catch {
    return new Date(iso).toLocaleTimeString();
  }
};
const parse = (key: string) => new Date(`${key}T12:00:00`); // noon: immune to DST edges
const keyOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (key: string, n: number) => keyOf(new Date(parse(key).getTime() + n * DAY));
const weekStart = (key: string) => {
  const d = parse(key);
  return addDays(key, -((d.getDay() + 6) % 7)); // Monday
};
const label = (key: string, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-IN", opts).format(parse(key));

export default function AppointmentsPage() {
  const { data, error, isLoading, mutate } = useAppointments({ limit: 100, offset: 0 });
  const now = useNow(60_000);
  const [view, setView] = useState<View>("week");
  const tz = data?.items[0]?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;

  const today = dayKey(now, tz);
  const [focus, setFocus] = useState<string>(today);
  const [open, setOpen] = useState<Appointment | null>(null);

  const byDay = useMemo(() => {
    const map = new Map<string, Appointment[]>();
    for (const a of data?.items ?? []) {
      const k = dayKey(a.starts_at, a.timezone);
      map.set(k, [...(map.get(k) ?? []), a]);
    }
    for (const list of map.values()) list.sort((a, b) => a.starts_at.localeCompare(b.starts_at));
    return map;
  }, [data]);

  const awaiting = useMemo(
    () => (data?.items ?? []).filter((a) => a.status === "requested").sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
    [data],
  );
  const overdue = awaiting.filter((a) => isOverdue(a, now)).length;

  const step = (dir: 1 | -1) => {
    if (view === "day") setFocus(addDays(focus, dir));
    else if (view === "week") setFocus(addDays(focus, 7 * dir));
    else {
      const d = parse(focus);
      d.setMonth(d.getMonth() + dir, 1);
      setFocus(keyOf(d));
    }
  };
  const title =
    view === "day" ? label(focus, { weekday: "long", day: "numeric", month: "long", year: "numeric" })
    : view === "week" ? `${label(weekStart(focus), { day: "numeric", month: "short" })} – ${label(addDays(weekStart(focus), 6), { day: "numeric", month: "short", year: "numeric" })}`
    : label(focus, { month: "long", year: "numeric" });

  return (
    <>
      <PageHeader
        title="Appointments"
        description="Customer bookings synced with your availability and calendar."
        actions={
          <div className="flex items-center gap-2">
            <span className="hidden sm:inline-flex items-center rounded-md border border-line bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600">
              Timezone: <span className="font-semibold text-slate-800 ml-1">{tz}</span>
            </span>
            <Link href="/settings" className={linkButton("secondary")}>
              Calendar settings
            </Link>
          </div>
        }
      />

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <Button variant="secondary" aria-label="Previous" onClick={() => step(-1)} className="px-2.5">
            <ChevronLeftIcon className="h-4 w-4" />
          </Button>
          <Button variant="secondary" aria-label="Next" onClick={() => step(1)} className="px-2.5">
            <ChevronRightIcon className="h-4 w-4" />
          </Button>
          <Button variant="secondary" onClick={() => setFocus(today)}>
            Today
          </Button>
          <h2 className="ml-2 text-base font-semibold tracking-tight text-slate-900" aria-live="polite">
            {title}
          </h2>
        </div>
        <div className="flex items-center gap-2">
          <span className="sm:hidden text-xs text-slate-500">{tz}</span>
          <Segmented
            label="Calendar view"
            value={view}
            onChange={setView}
            options={[
              { value: "day", label: "Day" },
              { value: "week", label: "Week" },
              { value: "month", label: "Month" },
            ]}
          />
        </div>
      </div>

      {awaiting.length > 0 && (
        <div
          role="status"
          data-testid="awaiting-approval"
          className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-gradient-to-r from-amber-50/90 via-amber-50/50 to-white p-4 shadow-card animate-fade-in"
        >
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-800 ring-1 ring-amber-200">
              <CalendarIcon className="h-5 w-5" />
            </span>
            <div className="text-sm">
              <p className="font-semibold text-slate-900">
                {awaiting.length} appointment{awaiting.length === 1 ? "" : "s"} waiting for your approval
              </p>
              <p className="text-slate-600">
                {overdue > 0
                  ? `${overdue} of them ${overdue === 1 ? "is" : "are"} already in the past: approve, reschedule or cancel so the customer knows.`
                  : "Customers are waiting to hear back. Approve to add them to your calendar."}
              </p>
            </div>
          </div>
          <Button onClick={() => setOpen(awaiting[0])}>
            Review {overdue > 0 ? "oldest" : "next"}
          </Button>
        </div>
      )}

      {isLoading ? (
        <Card><LoadingBlock rows={5} /></Card>
      ) : error || !data ? (
        <Card><ErrorState error={error} onRetry={() => mutate()} /></Card>
      ) : data.total === 0 ? (
        <Card>
          <EmptyState
            icon={<CalendarIcon className="h-6 w-6" />}
            title="Your upcoming appointments will appear here"
            description="When a customer picks a time, the appointment shows up on this calendar."
            action={<Link href="/settings" className={linkButton("secondary")}>Connect your calendar</Link>}
          />
        </Card>
      ) : view === "day" ? (
        <Card className="[&>div]:!p-0">
          {(byDay.get(focus) ?? []).length === 0 ? (
            <EmptyState title="Nothing scheduled" description="No appointments on this day." />
          ) : (
            <ul className="divide-y divide-line">{(byDay.get(focus) ?? []).map((a) => <Item key={a.id} a={a} now={now} onOpen={setOpen} />)}</ul>
          )}
        </Card>
      ) : view === "week" ? (
        <div className="grid gap-3 lg:grid-cols-7">
          {Array.from({ length: 7 }, (_, i) => addDays(weekStart(focus), i)).map((k) => {
            const items = byDay.get(k) ?? [];
            const past = k < today;
            return (
              <section
                key={k}
                className={cx(
                  "rounded-xl border p-3 shadow-card transition",
                  k === today ? "border-indigo-300 bg-white ring-2 ring-indigo-100" : past ? "border-line bg-slate-50/70" : "border-line bg-white",
                )}
                aria-label={label(k, { weekday: "long", day: "numeric", month: "long" })}
              >
                <h3 className={cx("mb-2 flex items-baseline justify-between text-xs font-semibold uppercase tracking-wider", k === today ? "text-indigo-600" : past ? "text-slate-400" : "text-slate-500")}>
                  <span>{label(k, { weekday: "short", day: "numeric" })}</span>
                  {k === today && <span className="normal-case tracking-normal text-indigo-500">Today</span>}
                </h3>
                <div className="space-y-2">
                  {items.length === 0 ? (
                    <p className="rounded-lg border border-dashed border-line py-3 text-center text-[11px] text-slate-400">Free</p>
                  ) : (
                    items.map((a) => <Chip key={a.id} a={a} now={now} onOpen={setOpen} />)
                  )}
                </div>
              </section>
            );
          })}
        </div>
      ) : (
        <MonthGrid focus={focus} today={today} byDay={byDay} onPick={(k) => { setFocus(k); setView("day"); }} />
      )}

      {data && data.total > 0 && (
        <ul className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500" aria-label="Colour key">
          {LEGEND.map((l) => (
            <li key={l.status} className="flex items-center gap-1.5">
              <span className={cx("h-2.5 w-2.5 rounded-sm", l.swatch)} aria-hidden="true" />
              {APPOINTMENT_STATUS_LABELS[l.status]}
            </li>
          ))}
        </ul>
      )}

      <AppointmentDrawer a={open} onClose={() => setOpen(null)} onChanged={setOpen} />
    </>
  );
}

function statusLine(a: Appointment, now: number) {
  return isOverdue(a, now) ? "Overdue request" : APPOINTMENT_STATUS_LABELS[a.status];
}

function Chip({ a, now, onOpen }: { a: Appointment; now: number; onOpen: (a: Appointment) => void }) {
  const muted = a.status === "cancelled" || a.status === "no_show";
  const overdue = isOverdue(a, now);
  return (
    <button
      type="button"
      onClick={() => onOpen(a)}
      aria-label={`${clock(a.starts_at, a.timezone)}, ${a.customer_name || formatPhone(a.customer_phone)}, ${statusLine(a, now)}`}
      className={cx(
        "group w-full rounded-lg border-l-[3px] bg-white p-2 text-left ring-1 ring-inset ring-line transition hover:-translate-y-px hover:bg-indigo-50/60 hover:shadow-card",
        BAR[a.status],
        muted && "bg-slate-50",
      )}
    >
      <p className={cx("tnum text-xs font-semibold text-slate-900", muted && "text-slate-500 line-through")}>{clock(a.starts_at, a.timezone)}</p>
      <p className={cx("truncate text-xs text-slate-700", muted && "text-slate-500 line-through")}>{a.customer_name || formatPhone(a.customer_phone)}</p>
      {!muted && <p className="truncate text-[11px] text-slate-500">{a.service_type ?? "Appointment"}</p>}
      <p className={cx("mt-1 truncate text-[11px] font-medium", overdue ? "text-rose-700" : STATUS_TEXT[a.status])}>{statusLine(a, now)}</p>
    </button>
  );
}

function Item({ a, now, onOpen }: { a: Appointment; now: number; onOpen: (a: Appointment) => void }) {
  return (
    <li>
      <button type="button" onClick={() => onOpen(a)} className="flex w-full items-center gap-4 px-5 py-4 text-left transition hover:bg-slate-50">
        <div className={cx("w-20 shrink-0 border-l-[3px] pl-3", BAR[a.status])}><p className="tnum text-sm font-semibold text-slate-900">{clock(a.starts_at, a.timezone)}</p></div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-slate-900">{a.customer_name || formatPhone(a.customer_phone)}</p>
          <p className="truncate text-xs text-slate-500">{[a.service_type, a.address].filter(Boolean).join(" · ") || "No job details"}</p>
          {isOverdue(a, now) && <p className="mt-0.5 text-xs font-medium text-rose-700">Past · needs a decision</p>}
        </div>
        <AppointmentStatusBadge status={a.status} />
      </button>
    </li>
  );
}

function MonthGrid({ focus, today, byDay, onPick }: { focus: string; today: string; byDay: Map<string, Appointment[]>; onPick: (k: string) => void }) {
  const first = parse(focus);
  first.setDate(1);
  const start = weekStart(keyOf(first));
  const cells = Array.from({ length: 42 }, (_, i) => addDays(start, i));
  const month = first.getMonth();
  return (
    <Card className="[&>div]:!p-0">
      <div className="grid grid-cols-7 border-b border-line text-center text-xs font-medium text-slate-500">
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <div key={d} className="py-2">{d}</div>)}
      </div>
      <div className="grid grid-cols-7">
        {cells.map((k) => {
          const items = byDay.get(k) ?? [];
          const inMonth = parse(k).getMonth() === month;
          return (
            <button
              key={k}
              type="button"
              onClick={() => onPick(k)}
              aria-label={`${label(k, { weekday: "long", day: "numeric", month: "long" })}, ${items.length} appointment${items.length === 1 ? "" : "s"}`}
              className={cx("min-h-16 border-b border-r border-line p-1.5 text-left transition hover:bg-slate-50 sm:min-h-24 sm:p-2", !inMonth && "bg-slate-50/60 text-slate-300")}
            >
              <span className={cx("tnum inline-flex h-6 w-6 items-center justify-center rounded-full text-xs", k === today ? "bg-indigo-600 font-semibold text-white" : "text-slate-700")}>{parse(k).getDate()}</span>
              {items.length > 0 && (
                <span
                  className={cx(
                    "mt-1 block truncate rounded px-1 py-0.5 text-[11px] font-medium",
                    items.some((a) => a.status === "requested") ? "bg-amber-50 text-amber-800" : "bg-indigo-50 text-indigo-700",
                  )}
                >
                  {items.length} {items.length === 1 ? "appt" : "appts"}
                  {items.some((a) => a.status === "requested") && " · to approve"}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </Card>
  );
}

function AppointmentDrawer({ a, onClose, onChanged }: { a: Appointment | null; onClose: () => void; onChanged: (a: Appointment) => void }) {
  const { data: lead } = useLead(a?.lead_id);
  return (
    <Drawer
      open={!!a}
      onClose={onClose}
      title={a ? a.customer_name || formatPhone(a.customer_phone) : "Appointment"}
      subtitle={a ? formatDateTime(a.starts_at) : undefined}
      footer={a && <AppointmentActions appointment={a} onChanged={onChanged} />}
    >
      {a && (
        <div className="space-y-5">
          <AppointmentStatusBadge status={a.status} />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-4 text-sm">
            <Row label="Customer">{a.customer_name || "Unknown"}</Row>
            <Row label="Phone">{formatPhone(a.customer_phone)}</Row>
            <Row label="Service">{a.service_type || "Not specified"}</Row>
            <Row label="Location">{a.address || "Not specified"}</Row>
            <Row label="Date">{new Intl.DateTimeFormat("en-IN", { timeZone: a.timezone, dateStyle: "full" }).format(new Date(a.starts_at))}</Row>
            <Row label="Time">{clock(a.starts_at, a.timezone)} – {clock(a.ends_at, a.timezone)}</Row>
          </dl>
          {a.notes && <Row label="Notes">{a.notes}</Row>}
          {a.status === "failed" && a.calendar_error && <p className="text-sm text-rose-700">Not booked: {a.calendar_error}</p>}
          {a.status === "cancelled" && a.cancelled_reason && <p className="text-sm text-slate-500">Reason: {a.cancelled_reason}</p>}
          <div className="flex flex-wrap gap-2">
            <Link href={`/leads/${a.lead_id}`} className={linkButton("secondary")}>Open lead</Link>
            {lead?.conversation_id && <Link href={`/conversations/${lead.conversation_id}`} className={linkButton("secondary")}>Open conversation</Link>}
          </div>
        </div>
      )}
    </Drawer>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-slate-900">{children}</dd>
    </div>
  );
}
