"use client";

import { Button, ErrorState, LoadingBlock, Notice, cx } from "@/components/ui/primitives";
import { useAvailability } from "@/lib/api/hooks";
import type { Slot } from "@/lib/api/types";

/** Lists open times returned by the backend. Times are shown in the business time zone. */
export function SlotPicker({
  leadId,
  selected,
  onSelect,
}: {
  leadId?: string;
  selected: string | null;
  onSelect: (slot: Slot) => void;
}) {
  const { data, error, isLoading, isValidating, mutate } = useAvailability(true, leadId);
  if (isLoading) return <LoadingBlock label="Checking the calendar…" />;
  if (error || !data) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (data.slots.length === 0) {
    return (
      <div className="space-y-2">
        <Notice tone="info">No open times in the next two weeks.</Notice>
        <Button variant="secondary" loading={isValidating} onClick={() => mutate()}>
          Check again
        </Button>
      </div>
    );
  }
  return (
    <div>
      <p className="mb-2 text-xs text-slate-500">
        Times in {data.timezone} · {data.duration_minutes} min
      </p>
      <div role="radiogroup" aria-label="Open times" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {data.slots.map((slot) => (
          <button
            key={slot.start}
            type="button"
            role="radio"
            aria-checked={selected === slot.start}
            onClick={() => onSelect(slot)}
            className={cx(
              "rounded-lg border px-3 py-2 text-left text-sm transition",
              selected === slot.start
                ? "border-indigo-600 bg-indigo-50 text-indigo-800"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50",
            )}
          >
            {slot.label}
          </button>
        ))}
      </div>
    </div>
  );
}
