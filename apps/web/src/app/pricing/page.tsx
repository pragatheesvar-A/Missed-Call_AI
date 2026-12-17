import type { Metadata } from "next";
import Link from "next/link";
import { PlanFacts } from "@/components/billing/plan-card";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { Card, linkButton } from "@/components/ui/primitives";
import { Tilt } from "@/components/ui/tilt";
import type { BillingCatalog } from "@/lib/api/types";
import { getEnv } from "@/lib/env";

export const metadata: Metadata = {
  title: "Pricing — MissedCall AI",
  description:
    "Simple monthly plans for MissedCall AI. Free 14-day trial, no credit card required.",
  alternates: { canonical: "/pricing" },
  openGraph: {
    title: "MissedCall AI Pricing",
    description: "Choose a plan that fits your business. Free 14-day trial on all plans.",
    url: "/pricing",
    type: "website",
  },
};

/** Read from the backend's plan catalogue (the only place prices are defined). Never throws. */
async function loadCatalog(): Promise<BillingCatalog | null> {
  try {
    const res = await fetch(`${getEnv().apiBaseUrl}/api/public/plans`, { next: { revalidate: 300 } });
    if (!res.ok) return null;
    return (await res.json()) as BillingCatalog;
  } catch {
    return null;
  }
}

export default async function PricingPage() {
  const catalog = await loadCatalog();
  return (
    <div className="min-h-dvh bg-background">
      <header className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
        <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
          <LogoMark />
          <Wordmark />
        </Link>
        <nav className="flex items-center gap-2" aria-label="Account">
          <Link href="/login" className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-600 transition hover:text-slate-900">
            Sign in
          </Link>
          <Link href="/signup" className={linkButton("primary")}>
            Start free trial
          </Link>
        </nav>
      </header>

      <main className="mx-auto max-w-6xl px-5 pb-20 pt-10">
        <div className="mx-auto max-w-2xl text-center">
          <h1 className="text-4xl font-semibold tracking-tight text-slate-900">Simple, monthly pricing</h1>
          {catalog && (
            <p className="mt-3 text-lg text-slate-600">
              Try everything free for {catalog.trial_days} days. No card needed. {catalog.trial_limits && (<>The trial includes up to {catalog.trial_limits.ai_replies_per_month.toLocaleString("en-IN")} assistant replies and {catalog.trial_limits.leads_per_month.toLocaleString("en-IN")} new leads. </>)}Pick a plan when you&apos;re ready.
            </p>
          )}
        </div>

        {catalog ? (
          <>
            <ul className="mt-12 grid gap-5 md:grid-cols-3" aria-label="Plans" data-testid="public-plans">
              {catalog.plans.map((plan) => (
                <li key={plan.code}>
                  <Tilt className="h-full" max={5}>
                  <Card fill className="depth h-full">
                    <PlanFacts
                      plan={plan}
                      footer={
                        <Link href="/signup" className={linkButton("secondary", "w-full")}>
                          Start free trial
                        </Link>
                      }
                    />
                  </Card>
                  </Tilt>
                </li>
              ))}
            </ul>
            <p className="mt-6 text-center text-sm text-slate-500">
              Prices are in Indian rupees, per month. You can change or cancel your plan at any time from Billing.
            </p>
          </>
        ) : (
          <Card className="mx-auto mt-12 max-w-md text-center">
            <p className="text-base font-semibold text-slate-900">Prices are unavailable right now</p>
            <p className="mt-1 text-sm text-slate-500">Please try again in a moment, or sign in to see the plans in your account.</p>
            <Link href="/login" className={linkButton("secondary", "mt-4")}>
              Sign in
            </Link>
          </Card>
        )}
      </main>
    </div>
  );
}
