import { describe, expect, it } from "vitest";
import type { Lead } from "@/lib/api/types";
import {
  avgResponseSeconds,
  countBy,
  dailyCounts,
  firstName,
  formatDuration,
  funnel,
  greeting,
  inRange,
  rangeFor,
  recoveryRate,
} from "@/lib/insights";

function lead(over: Partial<Lead> = {}): Lead {
  return {
    id: "l",
    status: "new",
    source: "missed_call",
    customer: { id: "c", phone: "+919876543210", name: null },
    customer_name: null,
    service_type: null,
    location: null,
    preferred_date: null,
    preferred_time: null,
    qualification_status: "pending",
    qualification_score: null,
    urgency: null,
    customer_intent: null,
    qualification_state: "NEW",
    qualification_reasons: [],
    priority: null,
    recommended_action: null,
    priority_reason: "",
    qualification_rules_version: null,
    qualification_evaluated_at: null,
    ai_summary: null,
    assigned_to: null,
    conversation_id: null,
    source_call_id: null,
    missed_call_at: null,
    first_response_at: null,
    qualified_at: null,
    closed_at: null,
    created_at: "2026-09-21T10:00:00Z",
    updated_at: "2026-09-21T10:00:00Z",
    ...over,
  };
}

describe("recovery metrics", () => {
  it("has no rate (not 0%) when there are no missed-call leads", () => {
    expect(recoveryRate([])).toBeNull();
    expect(recoveryRate([lead({ source: "manual", status: "engaged" })])).toBeNull();
  });

  it("counts a lead as recovered only once the customer has replied", () => {
    const leads = [
      lead({ status: "new" }),
      lead({ status: "contacted" }), // we messaged, nobody answered: not recovered
      lead({ status: "engaged" }),
      lead({ status: "qualified" }),
    ];
    expect(recoveryRate(leads)).toBe(50);
  });

  it("averages the time to first response and ignores unknown or negative gaps", () => {
    const leads = [
      lead({ missed_call_at: "2026-09-21T10:00:00Z", first_response_at: "2026-09-21T10:00:20Z" }),
      lead({ missed_call_at: "2026-09-21T10:00:00Z", first_response_at: "2026-09-21T10:00:40Z" }),
      lead({ missed_call_at: null, first_response_at: "2026-09-21T10:00:40Z" }),
      lead({ missed_call_at: "2026-09-21T10:05:00Z", first_response_at: "2026-09-21T10:00:00Z" }), // clock skew
    ];
    expect(avgResponseSeconds(leads)).toBe(30);
    expect(avgResponseSeconds([])).toBeNull();
  });

  it("builds a funnel whose steps can only narrow", () => {
    const leads = [
      lead({ status: "new" }),
      lead({ status: "contacted" }),
      lead({ status: "engaged" }),
      lead({ status: "qualified", qualification_status: "qualified" }),
      lead({ status: "booked", qualification_status: "qualified" }),
      lead({ source: "manual", status: "booked" }), // not from a missed call: excluded
    ];
    const steps = funnel(leads);
    expect(steps.map((s) => s.count)).toEqual([5, 4, 3, 2, 1]);
    for (let i = 1; i < steps.length; i++) expect(steps[i].count).toBeLessThanOrEqual(steps[i - 1].count);
  });
});

describe("ranges and buckets", () => {
  const now = new Date("2026-09-21T15:30:00").getTime();

  it("today starts at local midnight; 7 days includes today and the 6 before", () => {
    const today = rangeFor("today", now);
    expect(inRange("2026-09-21T00:10:00", today)).toBe(true);
    expect(inRange("2026-09-20T23:59:00", today)).toBe(false);
    const week = rangeFor("7d", now);
    expect(inRange("2026-09-15T08:00:00", week)).toBe(true);
    expect(inRange("2026-09-14T23:00:00", week)).toBe(false);
  });

  it("custom ranges are inclusive of the end day and fall back safely on bad input", () => {
    const r = rangeFor("custom", now, { from: "2026-09-10", to: "2026-09-12" });
    expect(inRange("2026-09-12T23:00:00", r)).toBe(true);
    expect(inRange("2026-09-13T00:00:01", r)).toBe(false);
    const bad = rangeFor("custom", now, { from: "nonsense", to: "" });
    expect(Number.isFinite(bad.from) && Number.isFinite(bad.to)).toBe(true);
  });

  it("buckets per day including empty days", () => {
    const out = dailyCounts(["2026-09-21T09:00:00", "2026-09-21T11:00:00", "2026-09-19T09:00:00", "2026-08-01T09:00:00"], 3, now);
    expect(out.map((d) => d.count)).toEqual([1, 0, 2]);
  });

  it("counts by label with a fallback, most common first", () => {
    const out = countBy([{ s: "AC repair" }, { s: "AC repair" }, { s: null }, { s: "Plumbing" }], (x) => x.s);
    expect(out).toEqual([
      { label: "AC repair", count: 2 },
      { label: "Other", count: 1 },
      { label: "Plumbing", count: 1 },
    ]);
  });
});

describe("small formatters", () => {
  it("formats durations", () => {
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(42)).toBe("42s");
    expect(formatDuration(135)).toBe("2m 15s");
    expect(formatDuration(3720)).toBe("1h 2m");
  });

  it("greets by the hour", () => {
    expect(greeting(new Date("2026-09-21T08:00:00"))).toBe("Good morning");
    expect(greeting(new Date("2026-09-21T13:00:00"))).toBe("Good afternoon");
    expect(greeting(new Date("2026-09-21T20:00:00"))).toBe("Good evening");
  });

  it("derives a friendly first name and never invents one", () => {
    expect(firstName("arun.kumar@example.com")).toBe("Arun");
    expect(firstName("RAHUL")).toBe("Rahul");
    expect(firstName("1234@example.com")).toBeNull();
    expect(firstName(null)).toBeNull();
  });
});

describe("missed call events", () => {
  const call = (over: Record<string, unknown>) =>
    ({ id: "c1", provider: "exotel", direction: "inbound", from_phone: "+919876543210", to_phone: null, status: "missed", raw_status: null, is_missed: true, duration_seconds: 0, lead_id: null, followup_status: "queued", created_at: "2026-09-21T10:00:00Z", ...over }) as import("@/lib/api/types").CallRecord;

  it("counts a missed-call lead that has no call record, and never counts a call twice", async () => {
    const { missedEvents } = await import("@/lib/insights");
    const withCall = lead({ id: "L1", missed_call_at: "2026-09-21T10:00:00Z" });
    const noCall = lead({ id: "L2", missed_call_at: "2026-09-21T11:00:00Z", first_response_at: "2026-09-21T11:00:05Z" });
    const manual = lead({ id: "L3", source: "manual" });
    const events = missedEvents([call({ lead_id: "L1" })], [withCall, noCall, manual]);
    expect(events.map((e) => e.id)).toEqual(["lead-L2", "call-c1"]); // newest first, no duplicate for L1, manual excluded
    expect(events[0].followup).toBe("queued");
  });

  it("ignores calls that were answered", async () => {
    const { missedEvents } = await import("@/lib/insights");
    expect(missedEvents([call({ is_missed: false, status: "completed" })], [])).toEqual([]);
  });
});
