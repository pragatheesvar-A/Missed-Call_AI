import type { ReactNode } from "react";
import type { BillingPlan } from "@/lib/api/types";
import { FEATURE_LABELS, formatMoney } from "@/lib/format";

/**
 * How a plan is presented: name, price and what is included. Used by BOTH the signed-in billing screen and
 * the public pricing page, and it only renders what the backend's plan catalogue says (no price, limit or
 * feature is written in the frontend), so the two screens can never disagree with each other or with the
 * amount actually charged.
 */
export function PlanFacts({ plan, footer }: { plan: BillingPlan; footer?: ReactNode }) {
  return (
    <>
      <p className="text-base font-semibold text-slate-900">{plan.name}</p>
      <p className="text-xs text-slate-500">{plan.tagline}</p>
      <p className="tnum mt-4 text-3xl font-semibold tracking-tight text-slate-900">
        {formatMoney(plan.price_paise, plan.currency)}
        <span className="text-sm font-normal text-slate-500"> / month</span>
      </p>
      <ul className="mt-4 space-y-2 border-t border-line pt-4 text-sm text-slate-700 [&>li]:flex [&>li]:items-start [&>li]:gap-2 [&>li]:before:mt-0.5 [&>li]:before:text-emerald-600 [&>li]:before:content-['✓']">
        <li>{plan.limits.leads_per_month.toLocaleString("en-IN")} leads / month</li>
        <li>{plan.limits.ai_replies_per_month.toLocaleString("en-IN")} assistant replies / month</li>
        <li>
          {plan.limits.phone_numbers} phone number{plan.limits.phone_numbers === 1 ? "" : "s"}
        </li>
        {plan.features.map((f) => (
          <li key={f}>{FEATURE_LABELS[f] ?? f}</li>
        ))}
      </ul>
      {footer && <div className="mt-auto pt-4">{footer}</div>}
    </>
  );
}
