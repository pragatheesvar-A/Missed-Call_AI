"use client";

import Link from "next/link";
import { useBillingSubscription } from "@/lib/api/hooks";

/** A one-line status strip: trial countdown, a failed payment, or a locked account. Silent when all is well. */
export function BillingBanner() {
  const { data } = useBillingSubscription();
  if (!data || data.state === "unenforced") return null;

  let text: string | null = null;
  let tone = "bg-amber-50 text-amber-900 border-amber-200";
  if (data.state === "trialing" && data.trial_days_left !== null) {
    text = `Free trial: ${data.trial_days_left} day${data.trial_days_left === 1 ? "" : "s"} left.`;
    tone = "bg-sky-50 text-sky-900 border-sky-200";
  } else if (data.state === "past_due") {
    text = "Your last payment failed. Update your payment method to keep everything running.";
  } else if (data.state === "cancelling") {
    text = "Your subscription is cancelled and ends at the close of the paid period.";
  } else if (data.state === "locked") {
    text = "Your subscription is not active. New calls are still saved as leads, but replies and follow-ups are paused.";
    tone = "bg-rose-50 text-rose-900 border-rose-200";
  }
  if (!text) return null;
  return (
    <div role="status" data-testid="billing-banner" className={`mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-sm ${tone}`}>
      <span>{text}</span>
      <Link href="/billing" className="font-medium underline">
        {data.state === "trialing" ? "Choose a plan" : "Billing"}
      </Link>
    </div>
  );
}
