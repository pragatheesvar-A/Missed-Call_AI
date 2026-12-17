"use client";

import { useState } from "react";
import { Segmented } from "@/components/ui/data";
import { Card, ErrorState, LoadingBlock } from "@/components/ui/primitives";
import { useBusinessSummary } from "@/lib/api/hooks";
import { formatDuration } from "@/lib/insights";

type Span = "1" | "7" | "30";
const SPAN_LABEL: Record<Span, string> = { "1": "24 hours", "7": "7 days", "30": "30 days" };

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2.5">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="tnum mt-0.5 text-lg font-semibold text-slate-900">{value}</dd>
    </div>
  );
}

/**
 * Business insight. Two clearly separate parts: the numbers, counted from your own records ("Measured"), and a
 * plain-language reading of those numbers by fixed rules ("Our reading", not a language model). The reading never
 * adds a figure that is not in the measured numbers, and stays empty when there is too little data to say anything.
 */
export function InsightsCard() {
  const [span, setSpan] = useState<Span>("7");
  const { data, error, isLoading, mutate } = useBusinessSummary(Number(span));
  const m = data?.measured;
  return (
    <Card
      title="Business insight"
      description={`The last ${SPAN_LABEL[span]}, from your own records.`}
      actions={
        <Segmented
          label="Period for business insight"
          value={span}
          onChange={setSpan}
          options={[
            { value: "1", label: "24 h" },
            { value: "7", label: "7 days" },
            { value: "30", label: "30 days" },
          ]}
        />
      }
    >
      {isLoading ? (
        <LoadingBlock rows={3} />
      ) : error || !data || !m ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : (
        <div className="space-y-4" data-testid="insights">
          <section aria-labelledby="measured-heading">
            <h3 id="measured-heading" className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Measured
            </h3>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <Stat label="Missed calls" value={m.missed_calls} />
              <Stat label="Customers replied" value={m.replied} />
              <Stat label="Qualified leads" value={m.qualified} />
              <Stat label="Appointments created" value={m.appointments} />
              <Stat label="Hot leads without a booking" value={m.open_hot_without_appointment} />
              <Stat label="First message after" value={m.avg_first_response_seconds === null ? "—" : formatDuration(m.avg_first_response_seconds)} />
            </dl>
          </section>
          <section aria-labelledby="reading-heading">
            <h3 id="reading-heading" className="mb-2 text-xs font-semibold uppercase tracking-wider text-violet-700">
              Our reading of the numbers
            </h3>
            {data.interpretation.length === 0 ? (
              <p className="text-sm text-slate-500" data-testid="no-reading">
                Not enough activity yet to say anything useful. Nothing is guessed.
              </p>
            ) : (
              <ul className="space-y-1.5 text-sm text-slate-700" data-testid="reading">
                {data.interpretation.map((o) => (
                  <li key={o.text} className="flex gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-violet-500" aria-hidden="true" />
                    {o.text}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs text-slate-500">Worked out by fixed rules from the measured numbers above. It is not a forecast and adds no figures of its own.</p>
          </section>
        </div>
      )}
    </Card>
  );
}
