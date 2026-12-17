/**
 * Numbers shown in the dashboard, missed-calls and analytics screens are DERIVED here from data the API
 * already returns. Each metric has one definition, written next to it, and unit tests pin it.
 * Nothing here invents a value: with no data the functions return 0 / null, and the UI says so.
 */
import type { Appointment, CallRecord, Conversation, Lead, LeadStatus } from "@/lib/api/types";
import { formatPhone } from "@/lib/format";

export type RangeKey = "today" | "7d" | "30d" | "custom";

export const RANGE_LABELS: Record<RangeKey, string> = { today: "Today", "7d": "7 days", "30d": "30 days", custom: "Custom" };

const DAY = 86_400_000;

/** Start of the local calendar day containing `ms`. */
export function startOfDay(ms: number): number {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

export interface Range {
  from: number;
  to: number;
}

export function rangeFor(key: RangeKey, now: number, custom?: { from: string; to: string }): Range {
  if (key === "today") return { from: startOfDay(now), to: now + 1 };
  if (key === "7d") return { from: startOfDay(now) - 6 * DAY, to: now + 1 };
  if (key === "30d") return { from: startOfDay(now) - 29 * DAY, to: now + 1 };
  const from = custom?.from ? new Date(`${custom.from}T00:00:00`).getTime() : startOfDay(now) - 6 * DAY;
  const to = custom?.to ? new Date(`${custom.to}T23:59:59.999`).getTime() : now + 1;
  return { from: Number.isNaN(from) ? startOfDay(now) - 6 * DAY : from, to: Number.isNaN(to) ? now + 1 : to };
}

export const inRange = (iso: string | null | undefined, r: Range): boolean => {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  return t >= r.from && t < r.to;
};

/* ----------------------------------------------------------------------------- leads */

/** The customer answered: the lead is engaged or beyond. ("contacted" means we messaged, nobody replied.) */
export const RECOVERED_STATUSES: readonly LeadStatus[] = ["engaged", "qualified", "booked", "completed"];

export const fromMissedCall = (l: Lead): boolean => l.source === "missed_call";
export const isRecovered = (l: Lead): boolean => fromMissedCall(l) && RECOVERED_STATUSES.includes(l.status);
export const isQualified = (l: Lead): boolean =>
  l.qualification_status === "qualified" || l.status === "qualified" || l.status === "booked" || l.status === "completed";
export const isBooked = (l: Lead): boolean => l.status === "booked" || l.status === "completed" || l.qualification_state === "BOOKED";
export const isUrgent = (l: Lead): boolean => l.urgency === "emergency" || l.urgency === "high" || l.qualification_state === "URGENT";

/** Recovered ÷ leads that came from a missed call. Null when there are none (never a made-up 0%). */
export function recoveryRate(leads: Lead[]): number | null {
  const base = leads.filter(fromMissedCall);
  if (base.length === 0) return null;
  return (base.filter(isRecovered).length / base.length) * 100;
}

/** Mean seconds from the missed call to our first message, over leads where both are known. */
export function avgResponseSeconds(leads: Lead[]): number | null {
  const gaps = leads
    .filter((l) => l.missed_call_at && l.first_response_at)
    .map((l) => (new Date(l.first_response_at!).getTime() - new Date(l.missed_call_at!).getTime()) / 1000)
    .filter((s) => s >= 0);
  if (gaps.length === 0) return null;
  return gaps.reduce((a, b) => a + b, 0) / gaps.length;
}

export interface FunnelStep {
  key: "missed" | "followed_up" | "replied" | "qualified" | "booked";
  label: string;
  count: number;
}

/** Each step is a subset of the one above it, so the bars only ever narrow. */
export function funnel(leads: Lead[]): FunnelStep[] {
  const base = leads.filter(fromMissedCall);
  const followed = base.filter((l) => l.status !== "new");
  const replied = base.filter(isRecovered);
  const qualified = replied.filter(isQualified);
  const booked = qualified.filter(isBooked);
  return [
    { key: "missed", label: "Missed calls", count: base.length },
    { key: "followed_up", label: "Followed up", count: followed.length },
    { key: "replied", label: "Customer replied", count: replied.length },
    { key: "qualified", label: "Qualified", count: qualified.length },
    { key: "booked", label: "Booked", count: booked.length },
  ];
}

export function countBy<T>(items: T[], key: (item: T) => string | null | undefined, fallback = "Other"): { label: string; count: number }[] {
  const map = new Map<string, number>();
  for (const item of items) {
    const label = (key(item) ?? "").trim() || fallback;
    map.set(label, (map.get(label) ?? 0) + 1);
  }
  return [...map.entries()].map(([label, count]) => ({ label, count })).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/** Missed calls per local day for the last `days` days, oldest first (zero days included). */
export function dailyCounts(isoTimes: string[], days: number, now: number): { day: number; count: number }[] {
  const start = startOfDay(now) - (days - 1) * DAY;
  const buckets = Array.from({ length: days }, (_, i) => ({ day: start + i * DAY, count: 0 }));
  for (const iso of isoTimes) {
    const i = Math.floor((startOfDay(new Date(iso).getTime()) - start) / DAY);
    if (i >= 0 && i < days) buckets[i].count += 1;
  }
  return buckets;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m}m ${Math.round(seconds % 60)}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

/* ------------------------------------------------------------------- missed calls */

export interface MissedEvent {
  id: string;
  at: string;
  leadId: string | null;
  phone: string | null;
  durationSeconds: number | null;
  callStatus: string;
  followup: string | null; // a code understood by followupLabel()
}

/**
 * Every missed call we know about. Real telephony writes a call record; a missed call that arrived some other
 * way (the simulated webhook, demo data) exists only as a lead with source "missed_call". Both count, and a
 * call that has its own record is never counted twice.
 */
export function missedEvents(calls: CallRecord[], leads: Lead[]): MissedEvent[] {
  const withRecord = new Set(calls.filter((c) => c.lead_id).map((c) => c.lead_id));
  const fromCalls: MissedEvent[] = calls
    .filter((c) => c.is_missed)
    .map((c) => ({ id: `call-${c.id}`, at: c.created_at, leadId: c.lead_id, phone: c.from_phone, durationSeconds: c.duration_seconds, callStatus: c.status, followup: c.followup_status }));
  const fromLeads: MissedEvent[] = leads
    .filter((l) => l.source === "missed_call" && !withRecord.has(l.id))
    .map((l) => ({
      id: `lead-${l.id}`,
      at: l.missed_call_at ?? l.created_at,
      leadId: l.id,
      phone: l.customer.phone,
      durationSeconds: null,
      callStatus: "missed",
      followup: l.first_response_at ? "queued" : null,
    }));
  return [...fromCalls, ...fromLeads].sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
}

/* ------------------------------------------------------------------------ activity */

export interface ActivityEvent {
  id: string;
  at: string;
  tone: "brand" | "ai" | "success" | "warning";
  text: string;
  href?: string;
}

/**
 * A live timeline built from real records only: a missed call, our follow-up, the customer's reply,
 * qualification and appointments. Newest first.
 */
export function buildActivity(input: {
  missed: MissedEvent[];
  leads: Lead[];
  conversations: Conversation[];
  appointments: Appointment[];
  nameFor: (leadId: string | null) => string;
  limit?: number;
}): ActivityEvent[] {
  const { missed, leads, conversations, appointments, nameFor, limit = 8 } = input;
  const events: ActivityEvent[] = [];
  for (const m of missed) {
    const who = m.leadId ? nameFor(m.leadId) : m.phone ? formatPhone(m.phone) : "an unknown caller";
    events.push({ id: m.id, at: m.at, tone: "warning", text: `Missed call from ${who}`, href: m.leadId ? `/leads/${m.leadId}` : undefined });
  }
  for (const l of leads) {
    const who = nameFor(l.id);
    if (l.first_response_at) events.push({ id: `fu-${l.id}`, at: l.first_response_at, tone: "ai", text: `AI followed up with ${who}`, href: `/leads/${l.id}` });
    if (l.qualified_at) events.push({ id: `q-${l.id}`, at: l.qualified_at, tone: "success", text: `${who} qualified as a lead`, href: `/leads/${l.id}` });
  }
  for (const cv of conversations) {
    if (cv.last_inbound_at) events.push({ id: `re-${cv.id}`, at: cv.last_inbound_at, tone: "brand", text: `${nameFor(cv.lead_id)} replied`, href: `/conversations/${cv.id}` });
  }
  for (const a of appointments) {
    const who = a.customer_name || "A customer";
    events.push({
      id: `ap-${a.id}`,
      at: a.created_at,
      tone: "success",
      text: a.status === "confirmed" ? `Appointment confirmed with ${who}` : `Appointment requested by ${who}`,
      href: `/leads/${a.lead_id}`,
    });
  }
  return events.sort((x, y) => new Date(y.at).getTime() - new Date(x.at).getTime()).slice(0, limit);
}

/** Greeting by local hour: "Good morning", "Good afternoon" or "Good evening". */
export function greeting(now: Date): string {
  const h = now.getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

/** First word of an e-mail's local part or a name, tidied for a greeting ("arun.k@x.com" → "Arun"). */
export function firstName(source: string | null | undefined): string | null {
  if (!source) return null;
  const local = source.includes("@") ? source.split("@")[0] : source;
  const word = local.split(/[._\-\s+]/).find((w) => /\p{L}/u.test(w));
  if (!word) return null;
  const clean = word.replace(/[^\p{L}]/gu, "");
  return clean ? clean[0].toUpperCase() + clean.slice(1).toLowerCase() : null;
}
