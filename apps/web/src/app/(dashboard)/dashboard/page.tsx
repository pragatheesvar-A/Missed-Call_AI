"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useNow } from "@/hooks/use-now";
import { ActionQueue } from "@/components/dashboard/action-queue";
import { AiPerformanceCard } from "@/components/dashboard/ai-performance-card";
import { AttentionBanner } from "@/components/dashboard/attention-banner";
import { FirstRunChecklist } from "@/components/dashboard/first-run-checklist";
import { InsightsCard } from "@/components/dashboard/insights-card";
import { LiveActivity } from "@/components/dashboard/live-activity";
import { RecoveryFlow } from "@/components/dashboard/recovery-flow";
import { RevenueCard } from "@/components/dashboard/revenue-card";
import { ServiceMap } from "@/components/dashboard/service-map";
import { TestAiPanel } from "@/components/dashboard/test-ai-panel";
import { VoiceCard } from "@/components/dashboard/voice-card";
import { LoadDemoDataButton, SimulateMissedCallButton } from "@/components/dev-tools";
import { KpiCard, ScoreRing } from "@/components/ui/data";
import { CalendarIcon, ChatIcon, ClockIcon, PhoneMissedIcon, TargetIcon, ArrowRightIcon } from "@/components/ui/icons";
import { Card, EmptyState, ErrorState, PageHeader, Skeleton, linkButton } from "@/components/ui/primitives";
import { PriorityBadge, StageBadge } from "@/components/ui/status-badge";
import { useAppointments, useConversations, useDashboard, useMe, useMissedCalls, useRecentLeads } from "@/lib/api/hooks";
import { formatPhone, leadName, SOURCE_LABELS, timeAgo } from "@/lib/format";
import { avgResponseSeconds, buildActivity, firstName, formatDuration, funnel, greeting, inRange, isRecovered, missedEvents, rangeFor, recoveryRate } from "@/lib/insights";

// Loaded after the first paint: the picture is not needed to read the numbers, and this keeps the page fast.
const BusinessCore = dynamic(() => import("@/components/dashboard/business-core").then((m) => m.BusinessCore), {
  ssr: false,
  loading: () => <Skeleton className="h-72 rounded-xl" />,
});

export default function DashboardPage() {
  const summary = useDashboard();
  const { data: me } = useMe();
  const calls = useMissedCalls();
  const leads = useRecentLeads();
  const convos = useConversations();
  const upcoming = useAppointments({ upcoming: true, limit: 10, offset: 0 });
  const now = useNow();
  const [showChecklist, setShowChecklist] = useState(true);
  const [showTestPanel, setShowTestPanel] = useState(true);

  const derived = useMemo(() => {
    const leadItems = leads.data?.items ?? [];
    const byId = new Map(leadItems.map((l) => [l.id, l]));
    const nameFor = (id: string | null) => {
      const l = id ? byId.get(id) : undefined;
      return l ? leadName(l) : "a customer";
    };
    const week = rangeFor("7d", now);
    const missed = missedEvents(calls.data?.items ?? [], leadItems);
    const missed7 = missed.filter((m) => inRange(m.at, week)).length;
    const weekLeads = leadItems.filter((l) => l.source === "missed_call" && inRange(l.created_at, week));
    return {
      missed7,
      recovered7: weekLeads.filter(isRecovered).length,
      rate: recoveryRate(weekLeads),
      response: avgResponseSeconds(weekLeads),
      steps: funnel(leadItems),
      events: buildActivity({
        missed: missed.slice(0, 20),
        leads: leadItems.slice(0, 30),
        conversations: convos.data?.items.slice(0, 30) ?? [],
        appointments: upcoming.data?.items ?? [],
        nameFor,
      }),
    };
  }, [calls.data, leads.data, convos.data, upcoming.data, now]);

  if (summary.isLoading) {
    return (
      <div className="space-y-6" role="status" aria-label="Loading dashboard">
        <Skeleton className="h-10 w-72" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
        </div>
        <Skeleton className="h-56 rounded-xl" />
      </div>
    );
  }
  if (summary.error || !summary.data) return <ErrorState error={summary.error} onRetry={() => summary.mutate()} />;
  const data = summary.data;
  const name = firstName(me?.user.email);

  return (
    <>
      <PageHeader
        title={`${greeting(new Date())}${name ? `, ${name}` : ""}`}
        description={
          <span className="flex flex-wrap items-center gap-2 text-xs sm:text-sm">
            <span>Here&apos;s how MissedCall AI recovered opportunities for your business.</span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-500/20">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
              AI Voice & SMS Active
            </span>
          </span>
        }
        actions={
          <>
            <SimulateMissedCallButton />
            <Link href="/analytics" className={linkButton("secondary")}>
              View analytics
            </Link>
          </>
        }
      />

      {data.total_leads === 0 ? (
        <div className="space-y-5">
          {/* First-run setup checklist */}
          {showChecklist && (
            <FirstRunChecklist onDismiss={() => setShowChecklist(false)} />
          )}

          {/* Test your AI panel */}
          {showTestPanel && (
            <TestAiPanel onDismiss={() => setShowTestPanel(false)} />
          )}

          {/* Educational empty state */}
          <Card>
            <EmptyState
              icon={<PhoneMissedIcon className="h-6 w-6" />}
              title="Waiting for your first missed call"
              description={
                <span>
                  When a customer calls and nobody answers, MissedCall AI immediately sends them a WhatsApp message, chats to understand their need, qualifies them as a lead, and books the job.{" "}
                  <strong>Nothing shows up here until a real or test call comes in.</strong>
                </span>
              }
              action={
                <>
                  <LoadDemoDataButton />
                  <Link href="/settings" className={linkButton("secondary")}>Check your setup</Link>
                </>
              }
            />

            {/* Mini flow diagram */}
            <div className="mt-6 border-t border-line pt-5">
              <p className="mb-4 text-center text-xs font-medium uppercase tracking-wider text-slate-400">What happens after a missed call</p>
              <div className="flex items-center justify-center gap-2 flex-wrap">
                {[
                  { label: "Missed Call", color: "bg-rose-100 text-rose-700 border-rose-200" },
                  { label: "AI WhatsApp", color: "bg-violet-100 text-violet-700 border-violet-200" },
                  { label: "Conversation", color: "bg-indigo-100 text-indigo-700 border-indigo-200" },
                  { label: "Qualified Lead", color: "bg-amber-100 text-amber-700 border-amber-200" },
                  { label: "Appointment", color: "bg-emerald-100 text-emerald-700 border-emerald-200" },
                ].map((step, i, arr) => (
                  <div key={step.label} className="flex items-center gap-2">
                    <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${step.color}`}>
                      {step.label}
                    </span>
                    {i < arr.length - 1 && <span className="text-slate-300 font-bold">→</span>}
                  </div>
                ))}
              </div>
            </div>
          </Card>
        </div>
      ) : (
        <div className="space-y-6">
          {/* First-run setup checklist (also shown when there IS data, until setup is complete) */}
          {showChecklist && (
            <FirstRunChecklist onDismiss={() => setShowChecklist(false)} />
          )}

          {/* Operational Attention Banner */}
          <AttentionBanner />

          {/* KPI Stat Cards */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <KpiCard
              label="Missed calls"
              value={calls.isLoading || leads.isLoading ? "…" : derived.missed7}
              hint="Last 7 days"
              icon={<PhoneMissedIcon className="h-4 w-4" />}
              testId="stat-Missed calls"
            />
            <KpiCard
              label="Recovered leads"
              value={leads.isLoading ? "…" : derived.recovered7}
              hint={derived.rate === null ? "Customers who replied" : `${derived.rate.toFixed(0)}% recovery rate`}
              icon={<TargetIcon className="h-4 w-4" />}
              tone="ai"
              testId="stat-Recovered leads"
            />
            <KpiCard
              label="Qualified leads"
              value={data.qualified_leads}
              hint={`${data.total_leads} leads in total`}
              icon={<ChatIcon className="h-4 w-4" />}
              tone="success"
              testId="stat-Qualified"
            />
            <KpiCard
              label="Upcoming appointments"
              value={upcoming.data?.total ?? "…"}
              hint={data.unread_conversations > 0 ? `${data.unread_conversations} unread chat${data.unread_conversations === 1 ? "" : "s"}` : "Nothing waiting"}
              icon={<CalendarIcon className="h-4 w-4" />}
              tone="warning"
              testId="stat-Appointments"
            />
            <KpiCard
              label="Avg. response time"
              value={derived.response === null ? "—" : formatDuration(derived.response)}
              hint="Missed call to first message"
              icon={<ClockIcon className="h-4 w-4" />}
              testId="stat-Response"
              className="col-span-2 lg:col-span-1"
            />
          </div>

          {/* Command Center Core & Insights */}
          <div className="grid items-start gap-6 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <BusinessCore />
            </div>
            <InsightsCard />
          </div>

          {/* Action Queue & Revenue */}
          <div className="grid items-start gap-6 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <ActionQueue />
            </div>
            <RevenueCard />
          </div>

          {/* AI Voice Operations & AI Performance Metrics */}
          <div className="grid items-start gap-6 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <VoiceCard />
            </div>
            <AiPerformanceCard />
          </div>

          {/* Service Area Heatmap Map & Live Activity */}
          <div className="grid items-start gap-6 xl:grid-cols-3">
            <Card
              title="Service Area & Inquiries Map"
              description="Real-time geographic clusters of customer service inquiries & leads."
              className="xl:col-span-2"
            >
              <ServiceMap leads={leads.data?.items ?? []} />
            </Card>
            <Card title="Live activity">
              <LiveActivity events={derived.events} />
            </Card>
          </div>

          {/* Lead Recovery Flow */}
          <Card title="Lead recovery flow" description="What happens after a missed call. Based on your latest 100 leads.">
            <RecoveryFlow steps={derived.steps} />
          </Card>

          {/* Recent Leads Table */}
          <Card
            title="Recent leads"
            actions={
              <Link href="/leads" className="inline-flex items-center gap-1 text-sm font-medium text-indigo-600 hover:text-indigo-700">
                View all <ArrowRightIcon className="h-4 w-4" />
              </Link>
            }
          >
            <ul className="-my-2 divide-y divide-line">
              {data.recent_leads.map((lead) => (
                <li key={lead.id}>
                  <Link href={`/leads/${lead.id}`} className="flex items-center gap-4 rounded-lg py-3 transition hover:bg-slate-50/70">
                    <ScoreRing score={lead.qualification_score} size={44} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-900">{leadName(lead)}</p>
                      <p className="truncate text-xs text-slate-500">
                        {lead.service_type || SOURCE_LABELS[lead.source] || lead.source}
                        {lead.location ? ` · ${lead.location}` : ""} · {formatPhone(lead.customer.phone)}
                      </p>
                    </div>
                    <div className="hidden text-right sm:block">
                      <span className="inline-flex items-center gap-1.5">
                        <PriorityBadge priority={lead.priority} reason={lead.priority_reason} />
                        <StageBadge stage={lead.qualification_state} />
                      </span>
                      <p className="mt-1 text-xs text-slate-500">{timeAgo(lead.created_at)}</p>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}
    </>
  );
}
