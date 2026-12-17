"use client";

import { useEffect, useRef, useState } from "react";
import { startCheckout } from "@/components/billing/checkout";
import { PlanFacts } from "@/components/billing/plan-card";
import { Pill, type Tone } from "@/components/ui/data";
import { Tilt } from "@/components/ui/tilt";
import { Button, Card, ErrorState, LoadingBlock, Notice, cx } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { useBillingPlans, useBillingSubscription, useInvoices, usePayments } from "@/lib/api/hooks";
import type { BillingPlan, BillingSubscription, PlanCode } from "@/lib/api/types";
import { formatDateTime, formatMoney } from "@/lib/format";
import { safeHttpsUrl } from "@/lib/safe-url";

const STATE_LABEL: Record<string, string> = {
  trialing: "Free trial",
  active: "Active",
  past_due: "Payment failed",
  cancelling: "Cancelled (paid until period end)",
  locked: "Not active",
  unenforced: "Development mode · billing checks are off",
};
const METRIC_LABEL: Record<string, string> = {
  leads: "New leads this month",
  ai_replies: "Assistant replies this month",
  // Tracked (app.billing.plans.Metric) but not yet plan-limited, so this panel - which only ever
  // renders metrics the backend returns a limit for - will not show these today. The label exists
  // so a future limit never ships without one (see tests/unit/test_billing_contract.py).
  voice_calls: "AI voice calls this month",
  voice_minutes: "AI voice minutes this month",
};
const REASON_LABEL: Record<string, string> = {
  trial_expired: "Your free trial has ended.",
  payment_failed: "Your payment could not be collected.",
  cancelled: "Your subscription was cancelled.",
  period_ended: "Your paid period has ended.",
  expired: "Your subscription expired.",
  paused: "Your subscription is paused.",
  not_subscribed: "You have not subscribed yet.",
};
const TIER: Record<PlanCode, number> = { starter: 1, growth: 2, pro: 3 };
const PAYMENT_STATUS_LABEL: Record<string, string> = {
  captured: "Paid",
  failed: "Failed",
  refunded: "Refunded",
  pending: "Pending",
};
const PAYMENT_STATUS_TONE: Record<string, Tone> = { captured: "success", failed: "danger", refunded: "info", pending: "warning" };
// Razorpay's invoice statuses. Anything unexpected is shown as-is rather than hidden.
const INVOICE_STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  issued: "Issued",
  partially_paid: "Partly paid",
  paid: "Paid",
  cancelled: "Cancelled",
  expired: "Expired",
  deleted: "Deleted",
};
const INVOICE_STATUS_TONE: Record<string, Tone> = { paid: "success", issued: "info", partially_paid: "warning", expired: "danger", cancelled: "neutral", draft: "neutral", deleted: "neutral" };

function UsageBars({ sub }: { sub: BillingSubscription }) {
  return (
    <div className="space-y-3">
      {sub.usage.map((u) => {
        const pct = u.limit > 0 ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0;
        return (
          <div key={u.metric}>
            <div className="flex justify-between text-sm">
              <span className="text-slate-700">{METRIC_LABEL[u.metric] ?? u.metric}</span>
              <span className="text-slate-500" data-testid={`usage-${u.metric}`}>
                {u.used.toLocaleString("en-IN")} / {u.limit.toLocaleString("en-IN")}
              </span>
            </div>
            <div className="mt-1 h-2 rounded-full bg-slate-100" role="progressbar" aria-label={METRIC_LABEL[u.metric] ?? u.metric} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
              <div className={cx("h-2 rounded-full", pct >= 100 ? "bg-rose-500" : pct >= 80 ? "bg-amber-500" : "bg-indigo-500")} style={{ width: `${pct}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Tenant billing: current plan, plan cards (from the API: no price is written here), usage, history, cancel. */
export function BillingPanel({ canManage, businessName }: { canManage: boolean; businessName: string }) {
  const [waiting, setWaiting] = useState(false);
  const { data: sub, error, isLoading, mutate } = useBillingSubscription(waiting ? 2_000 : undefined);
  const catalog = useBillingPlans();
  const payments = usePayments();
  const invoices = useInvoices();
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const before = useRef<string | null>(null);

  // After Checkout closes we only *wait to hear* from the server: the state changes when the webhook lands.
  useEffect(() => {
    if (!waiting || !sub) return;
    if (sub.status !== before.current) {
      setWaiting(false);
      setMessage({ tone: "success", text: "Payment confirmed." });
    }
  }, [waiting, sub]);
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => {
      setWaiting(false);
      setMessage({ tone: "info", text: "We have not heard back from the payment provider yet. This page updates as soon as we do." });
    }, 60_000);
    return () => clearTimeout(timer);
  }, [waiting]);

  if (isLoading) return <LoadingBlock />;
  if (error || !sub) return <ErrorState error={error} onRetry={() => mutate()} />;

  // With billing checks off the effective state is "unenforced"; the stored status still says which plan is really paid for.
  const effective = sub.state === "unenforced" ? sub.status : sub.state;
  const live = effective === "active" || effective === "past_due" || (effective === "trialing" && sub.has_provider_subscription);
  const nothingPurchasable = sub.billing_configured && !!catalog.data && catalog.data.plans.every((p) => !p.purchasable);
  const pay = (plan: BillingPlan) => async () => {
    setBusy(plan.code);
    setMessage(null);
    try {
      before.current = sub.status;
      await startCheckout(plan.code, businessName, () => setWaiting(true));
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(null);
    }
  };
  const change = (plan: BillingPlan) => async () => {
    setBusy(plan.code);
    setMessage(null);
    try {
      const result = await apiFetch<{ message: string }>("/billing/change-plan", { method: "POST", body: { plan: plan.code } });
      setMessage({ tone: "info", text: result.message });
      await mutate();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(null);
    }
  };
  const cancel = async () => {
    if (!confirmCancel) { setConfirmCancel(true); return; }
    setConfirmCancel(false);
    setBusy("cancel");
    setMessage(null);
    try {
      const result = await apiFetch<{ message: string }>("/billing/cancel", { method: "POST" });
      setMessage({ tone: "success", text: result.message });
      await mutate();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(null);
    }
  };

  const current = catalog.data?.plans.find((p) => p.code === sub.plan_code);
  return (
    <div className="space-y-5">
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {waiting && <Notice tone="info">Confirming your payment with the payment provider…</Notice>}
      {!sub.billing_configured && <Notice tone="info">Payments are not configured on this server yet, so plans cannot be purchased.</Notice>}
      {nothingPurchasable && (
        <Notice tone="info">
          <span data-testid="plans-not-purchasable">Online payment is not switched on yet, so plans cannot be bought right now. Your current access is not affected.</span>
        </Notice>
      )}

      <Card title="Your subscription">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-lg font-semibold text-slate-900" data-testid="current-plan">
              {sub.state === "locked" ? "No active plan" : (current?.name ?? sub.plan_code)}
            </p>
            <p className="text-sm text-slate-600" data-testid="subscription-state">
              {STATE_LABEL[sub.state] ?? sub.state}
              {sub.state === "trialing" && sub.trial_days_left !== null ? ` · ${sub.trial_days_left} day${sub.trial_days_left === 1 ? "" : "s"} left` : ""}
              {sub.current_period_end && sub.state !== "trialing" && sub.state !== "unenforced" ? ` · until ${formatDateTime(sub.current_period_end)}` : ""}
            </p>
            {sub.state === "unenforced" && !live && sub.status !== "trialing" && (
              <p className="mt-1 text-sm text-amber-700" data-testid="stored-status">
                Your saved subscription is {sub.status}. Everything works on this development server, but a live server would lock paid features until you subscribe.
              </p>
            )}
            {sub.state === "locked" && sub.reason && <p className="mt-1 text-sm text-rose-700">{REASON_LABEL[sub.reason] ?? sub.reason}</p>}
            {sub.pending_plan_code && (
              <p className="mt-1 text-sm text-slate-600" data-testid="pending-change">
                Change to {catalog.data?.plans.find((p) => p.code === sub.pending_plan_code)?.name ?? sub.pending_plan_code} requested. It applies once the payment provider confirms it.
              </p>
            )}
            {sub.cancel_at_period_end && sub.status !== "cancelled" && <p className="mt-1 text-sm text-slate-600">Cancellation scheduled.</p>}
          </div>
          {canManage && sub.state !== "locked" && sub.state !== "cancelling" && !sub.cancel_at_period_end && (
            confirmCancel ? (
              <div className="flex items-center gap-2">
                <p className="text-xs text-slate-600">Cancel? You keep access until period end.</p>
                <Button variant="danger" loading={busy === "cancel"} onClick={cancel}>Confirm</Button>
                <Button variant="ghost" onClick={() => setConfirmCancel(false)}>Keep plan</Button>
              </div>
            ) : (
              <Button variant="secondary" loading={busy === "cancel"} onClick={cancel}>
                Cancel subscription
              </Button>
            )
          )}
        </div>
        <div className="mt-4">
          <UsageBars sub={sub} />
        </div>
      </Card>

      <div className="grid gap-4 md:grid-cols-3" data-testid="plan-cards">
        {catalog.data?.plans.map((plan) => {
          const isCurrent = plan.code === sub.plan_code && live;
          const label = live ? (TIER[plan.code] > TIER[sub.plan_code] ? "Upgrade" : "Downgrade") : "Subscribe";
          return (
            <Tilt key={plan.code} max={4} className="h-full">
            <Card fill className={cx("depth relative h-full", isCurrent && "border-indigo-300 ring-2 ring-indigo-500/80")}>
              <PlanFacts
                plan={plan}
                footer={
                  <>
                {isCurrent ? (
                  <p className="rounded-lg bg-indigo-50 py-2 text-center text-sm font-medium text-indigo-700">Current plan</p>
                ) : (
                  canManage && (
                    <Button
                      className="w-full"
                      variant={live ? "secondary" : "primary"}
                      disabled={!plan.purchasable || !sub.billing_configured || sub.state === "cancelling"}
                      loading={busy === plan.code}
                      onClick={live ? change(plan) : pay(plan)}
                    >
                      {plan.purchasable ? `${label} to ${plan.name}` : "Not available yet"}
                    </Button>
                  )
                )}
                  </>
                }
              />
            </Card>
            </Tilt>
          );
        })}
      </div>
      {live && (
        <p className="text-xs text-slate-500">
          Plan changes are not possible on subscriptions paid with UPI or eMandate (a Razorpay restriction): cancel at the end of the period and subscribe to the new plan.
        </p>
      )}

      <Card title="Payments">
        {!payments.data || payments.data.items.length === 0 ? (
          <p className="text-sm text-slate-500">No payments yet.</p>
        ) : (
          <ul className="divide-y divide-slate-100" data-testid="payments">
            {payments.data.items.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>
                  {formatMoney(p.amount, p.currency)} <span className="text-slate-500">· {formatDateTime(p.occurred_at)}</span>
                  {p.failure_reason && <span className="block text-xs text-rose-700">{p.failure_reason}</span>}
                </span>
                <Pill tone={PAYMENT_STATUS_TONE[p.status] ?? "neutral"}>{PAYMENT_STATUS_LABEL[p.status] ?? p.status}</Pill>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Invoices">
        {!invoices.data || invoices.data.items.length === 0 ? (
          <p className="text-sm text-slate-500">No invoices yet.</p>
        ) : (
          <ul className="divide-y divide-slate-100" data-testid="invoices">
            {invoices.data.items.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>
                  {i.invoice_number ?? "Invoice"} · {formatMoney(i.amount, i.currency)}
                  <span className="text-slate-500"> · {formatDateTime(i.issued_at)}</span>
                </span>
                <span className="flex items-center gap-3">
                  <Pill tone={INVOICE_STATUS_TONE[i.status] ?? "neutral"}>{INVOICE_STATUS_LABEL[i.status] ?? i.status}</Pill>
                {safeHttpsUrl(i.hosted_url) && (
                  <a href={safeHttpsUrl(i.hosted_url) ?? undefined} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline">
                    View
                  </a>
                )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
