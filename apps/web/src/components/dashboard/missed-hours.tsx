"use client";

import { useState } from "react";
import { Segmented } from "@/components/ui/data";
import { Card, ErrorState, LoadingBlock, cx } from "@/components/ui/primitives";
import { useMissedHours } from "@/lib/api/hooks";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const FULL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
type Span = "30" | "90";

/** Five steps of colour from "none" to "the busiest hour". Colour is never the only carrier: every cell has a label. */
export function heatLevel(count: number, max: number): 0 | 1 | 2 | 3 | 4 {
  if (count <= 0 || max <= 0) return 0;
  return Math.min(4, Math.max(1, Math.ceil((count / max) * 4))) as 1 | 2 | 3 | 4;
}
const LEVEL_CLASS = ["bg-slate-100", "bg-indigo-100", "bg-indigo-300", "bg-indigo-600", "bg-indigo-800"];

const pad = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** When callers are missed: weekday x hour in the business's own time zone, with a plain-language suggestion. */
export function MissedHoursCard() {
  const [span, setSpan] = useState<Span>("30");
  const { data, error, isLoading, mutate } = useMissedHours(Number(span));
  const max = data ? Math.max(0, ...data.grid.flat()) : 0;

  return (
    <Card
      title="When you miss calls"
      description={data ? `Missed calls by day and hour, in ${data.timezone} time.` : "Missed calls by day and hour."}
      actions={
        <Segmented
          label="Period for the missed-call heatmap"
          value={span}
          onChange={setSpan}
          options={[
            { value: "30", label: "30 days" },
            { value: "90", label: "90 days" },
          ]}
        />
      }
    >
      {isLoading ? (
        <LoadingBlock rows={4} />
      ) : error || !data ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : data.total === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">No missed calls in this period yet.</p>
      ) : (
        <div className="space-y-4" data-testid="missed-hours">
          {data.suggestion && (
            <p className="rounded-lg bg-indigo-50 px-3.5 py-2.5 text-sm text-indigo-900" data-testid="missed-hours-suggestion">
              {data.suggestion}
            </p>
          )}
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[640px] border-separate border-spacing-0.5 text-xs">
              <caption className="sr-only">Missed calls by weekday and hour</caption>
              <thead>
                <tr>
                  <th scope="col" className="w-10">
                    <span className="sr-only">Day</span>
                  </th>
                  {Array.from({ length: 24 }, (_, h) => (
                    <th key={h} scope="col" className="tnum pb-1 text-center font-normal text-slate-500">
                      {h % 3 === 0 ? h : <span className="sr-only">{h}</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.grid.map((row, d) => (
                  <tr key={d}>
                    <th scope="row" className="pr-2 text-left font-medium text-slate-600">
                      <span aria-hidden="true">{DAYS[d]}</span>
                      <span className="sr-only">{FULL_DAYS[d]}</span>
                    </th>
                    {row.map((count, h) => (
                      <td
                        key={h}
                        className={cx("h-6 rounded-sm text-center", LEVEL_CLASS[heatLevel(count, max)], heatLevel(count, max) >= 3 && "text-white")}
                        title={`${FULL_DAYS[d]} ${pad(h)}: ${count} missed call${count === 1 ? "" : "s"}`}
                      >
                        {count > 0 ? <span className="tnum">{count}</span> : <span className="sr-only">0</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-500">
            {data.total} missed call{data.total === 1 ? "" : "s"}
            {data.outside_hours !== null ? `, ${data.outside_hours} outside your working hours` : ""}. Darker means more.
          </p>
        </div>
      )}
    </Card>
  );
}
