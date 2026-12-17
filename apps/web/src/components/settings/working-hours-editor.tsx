"use client";

import { Button, Input } from "@/components/ui/primitives";
import type { DayKey, TimeRange, WorkingHours } from "@/lib/api/types";

export const DAYS: Array<{ key: DayKey; label: string }> = [
  { key: "mon", label: "Monday" },
  { key: "tue", label: "Tuesday" },
  { key: "wed", label: "Wednesday" },
  { key: "thu", label: "Thursday" },
  { key: "fri", label: "Friday" },
  { key: "sat", label: "Saturday" },
  { key: "sun", label: "Sunday" },
];

export const DEFAULT_RANGE: TimeRange = { start: "09:00", end: "18:00" };
const MAX_RANGES = 4;

/** Days that are closed (no ranges) are omitted from the object the API receives. */
export function normalizeHours(hours: WorkingHours): WorkingHours {
  const out: WorkingHours = {};
  for (const { key } of DAYS) {
    const ranges = hours[key];
    if (ranges && ranges.length > 0) out[key] = ranges;
  }
  return out;
}

export function WorkingHoursEditor({
  value,
  onChange,
  disabled = false,
}: {
  value: WorkingHours;
  onChange: (next: WorkingHours) => void;
  disabled?: boolean;
}) {
  const setDay = (day: DayKey, ranges: TimeRange[]) => onChange({ ...value, [day]: ranges });

  return (
    <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
      {DAYS.map(({ key, label }) => {
        const ranges = value[key] ?? [];
        const open = ranges.length > 0;
        return (
          <li key={key} className="flex flex-col gap-2 px-3 py-2.5 sm:flex-row sm:items-start">
            <label className="flex w-40 items-center gap-2 pt-1.5 text-sm font-medium text-slate-700">
              <input
                type="checkbox"
                checked={open}
                disabled={disabled}
                onChange={(e) => setDay(key, e.target.checked ? [{ ...DEFAULT_RANGE }] : [])}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                aria-label={`${label} open`}
              />
              {label}
            </label>
            <div className="flex-1 space-y-2">
              {!open && <p className="pt-1.5 text-sm text-slate-500">Closed</p>}
              {ranges.map((range, index) => (
                <div key={index} className="flex items-center gap-2">
                  <Input
                    type="time"
                    aria-label={`${label} opens`}
                    value={range.start}
                    disabled={disabled}
                    onChange={(e) => setDay(key, ranges.map((r, i) => (i === index ? { ...r, start: e.target.value } : r)))}
                    className="w-32"
                  />
                  <span className="text-slate-500">to</span>
                  <Input
                    type="time"
                    aria-label={`${label} closes`}
                    value={range.end}
                    disabled={disabled}
                    onChange={(e) => setDay(key, ranges.map((r, i) => (i === index ? { ...r, end: e.target.value } : r)))}
                    className="w-32"
                  />
                  <Button
                    variant="ghost"
                    disabled={disabled}
                    aria-label={`Remove ${label} time range`}
                    onClick={() => setDay(key, ranges.filter((_, i) => i !== index))}
                    className="px-2"
                  >
                    ✕
                  </Button>
                </div>
              ))}
              {open && ranges.length < MAX_RANGES && (
                <Button
                  variant="ghost"
                  disabled={disabled}
                  onClick={() => setDay(key, [...ranges, { start: "14:00", end: "18:00" }])}
                  className="px-2 py-1 text-xs"
                >
                  + Add hours
                </Button>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
