"use client";

import Link from "next/link";
import { Card, ErrorState, Skeleton } from "@/components/ui/primitives";
import { useRevenue } from "@/lib/api/hooks";
import { formatMoney } from "@/lib/format";

const DAYS = 30;

/** Estimated revenue from missed calls that became jobs. An estimate, and never shown without a job value. */
export function RevenueCard() {
  const { data, error, isLoading, mutate } = useRevenue(DAYS);
  return (
    <Card title="Revenue recovered" description={`Estimate for the last ${DAYS} days`}>
      {isLoading ? (
        <div role="status" aria-label="Loading revenue">
          <Skeleton className="h-10 w-40" />
          <Skeleton className="mt-3 h-4 w-56" />
        </div>
      ) : error || !data ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : (
        <div data-testid="revenue-card">
          {data.estimated_paise === null ? (
            <>
              <p className="text-sm text-slate-600">
                Set the average value of one job to see what recovered customers are worth to you.
              </p>
              <Link href="/settings" className="mt-2 inline-block text-sm font-medium text-indigo-600 hover:text-indigo-700">
                Set it in Settings, under the AI assistant
              </Link>
            </>
          ) : data.booked + data.completed === 0 ? (
            <p className="text-sm text-slate-600" data-testid="revenue-none-yet">
              No booked or completed jobs from missed calls yet. Approved bookings and finished jobs are counted here.
            </p>
          ) : (
            <>
              <p className="tnum text-3xl font-semibold tracking-tight text-slate-900" data-testid="revenue-estimated">
                {formatMoney(data.estimated_paise, data.currency)}
              </p>
              <p className="mt-1 text-sm text-slate-600">
                estimated, from {data.booked + data.completed} booked or completed job{data.booked + data.completed === 1 ? "" : "s"}
              </p>
              <p className="mt-3 text-xs text-slate-500" data-testid="revenue-confirmed">
                {formatMoney(data.confirmed_paise ?? 0, data.currency)} confirmed from {data.completed} completed job{data.completed === 1 ? "" : "s"}.
                Bookings can still fall through.
              </p>
            </>
          )}
          <p className="mt-3 border-t border-line pt-3 text-xs text-slate-500">
            {data.missed_call_leads} customer{data.missed_call_leads === 1 ? "" : "s"} came from missed calls; {data.booked} booked, {data.completed} completed.
          </p>
        </div>
      )}
    </Card>
  );
}
