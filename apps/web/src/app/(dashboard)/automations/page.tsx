"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { AiBadge, LiveDot, Pill, type Tone } from "@/components/ui/data";
import { BellIcon, CalendarIcon, CheckIcon, ChatIcon, ClockIcon, PhoneMissedIcon, SparkleIcon, WhatsAppIcon } from "@/components/ui/icons";
import { Card, ErrorState, LoadingBlock, PageHeader, cx } from "@/components/ui/primitives";
import { useCalendarStatus, useSettings, useTelephony, useWhatsAppStatus } from "@/lib/api/hooks";

interface NodeDef {
  key: string;
  title: string;
  description: string;
  icon: ReactNode;
  ai?: boolean;
  state: { tone: Tone; text: string };
  fix?: { href: string; label: string };
}

/**
 * The fixed pipeline every missed call goes through. This screen shows the REAL status of each stage,
 * taken from your actual settings. (The order is built into the product; it is not an editable rules engine.)
 */
export default function AutomationsPage() {
  const tel = useTelephony();
  const wa = useWhatsAppStatus();
  const settings = useSettings();
  const cal = useCalendarStatus();

  if (tel.isLoading || wa.isLoading || settings.isLoading) return <LoadingBlock rows={6} />;
  const failure = tel.error || wa.error || settings.error;
  if (failure) return <ErrorState error={failure} onRetry={() => { void tel.mutate(); void wa.mutate(); void settings.mutate(); }} />;

  const hasNumber = (tel.data?.numbers.length ?? 0) > 0;
  const consent = tel.data?.consent.confirmed ?? false;
  const waActive = wa.data?.channel?.status === "active" || (wa.data?.provider === "simulated" && !!wa.data?.enabled);
  const aiOn = settings.data?.ai_enabled ?? false;
  const calOn = cal.data?.connected ?? false;
  const auto = settings.data?.auto_confirm_appointments ?? false;

  const nodes: NodeDef[] = [
    {
      key: "call", title: "Missed call", description: "A customer rings your business number and nobody answers.",
      icon: <PhoneMissedIcon />,
      state: hasNumber ? { tone: "success", text: "Watching your number" } : { tone: "warning", text: "No number connected" },
      fix: hasNumber ? undefined : { href: "/settings", label: "Connect a number" },
    },
    {
      key: "wait", title: "Short wait", description: "A few seconds so a call that is being picked up late is not chased.",
      icon: <ClockIcon />, state: { tone: "success", text: "Built in" },
    },
    {
      key: "send", title: "Send WhatsApp", description: "The customer gets a friendly message from your business.",
      icon: <WhatsAppIcon />,
      state: !waActive ? { tone: "warning", text: "WhatsApp not connected" } : !consent ? { tone: "warning", text: "Off until you confirm caller consent" } : { tone: "success", text: "Active" },
      fix: !waActive || !consent ? { href: "/settings", label: "Review messaging" } : undefined,
    },
    {
      key: "ai", title: "AI conversation", description: "The assistant asks for the service, location and a convenient time.",
      icon: <SparkleIcon />, ai: true,
      state: aiOn ? { tone: "ai", text: "Assistant on" } : { tone: "warning", text: "Assistant paused" },
      fix: aiOn ? undefined : { href: "/settings", label: "Turn assistant on" },
    },
    {
      key: "qualify", title: "Qualify lead", description: "Details are scored with your own rules. Nothing is guessed.",
      icon: <CheckIcon />, state: { tone: "success", text: "Built in" },
    },
    {
      key: "notify", title: "If qualified: notify you", description: "Urgent or ready-to-book customers are highlighted in your dashboard.",
      icon: <BellIcon />, state: { tone: "success", text: "Built in" },
    },
    {
      key: "book", title: "Offer an appointment", description: auto ? "Times are booked automatically once the calendar confirms." : "You approve each request before it is confirmed.",
      icon: <CalendarIcon />,
      state: calOn ? { tone: "success", text: auto ? "Auto-confirm on" : "You approve requests" } : { tone: "warning", text: "Calendar not connected" },
      fix: calOn ? undefined : { href: "/settings", label: "Connect calendar" },
    },
  ];

  const ready = nodes.filter((n) => n.state.tone !== "warning").length;

  return (
    <>
      <PageHeader title="Automations" description="How MissedCall AI handles every missed call, step by step." />
      <Card className="mb-6">
        <div className="flex flex-wrap items-center gap-3">
          <LiveDot tone={ready === nodes.length ? "success" : "warning"} />
          <p className="text-sm text-slate-700">
            <span className="font-semibold text-slate-900">{ready} of {nodes.length}</span> steps ready
            {ready < nodes.length ? ". Finish the highlighted steps for a complete flow." : ". Everything is running."}
          </p>
        </div>
      </Card>

      <ol className="mx-auto max-w-2xl" aria-label="Missed call automation steps">
        {nodes.map((n, i) => (
          <li key={n.key}>
            <div className={cx("rounded-xl border bg-white p-4 shadow-card transition-[box-shadow,transform] duration-200 hover:-translate-y-px hover:shadow-lift", n.ai ? "border-violet-200" : "border-line")}>
              <div className="flex items-start gap-3.5">
                <span className={cx("flex h-10 w-10 shrink-0 items-center justify-center rounded-xl", n.ai ? "bg-violet-600 text-white" : "bg-indigo-50 text-indigo-600")}>{n.icon}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-sm font-semibold tracking-tight text-slate-900">{n.title}</h2>
                    {n.ai && <AiBadge />}
                  </div>
                  <p className="mt-0.5 text-sm text-slate-500">{n.description}</p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-3">
                    <Pill tone={n.state.tone}>{n.state.text}</Pill>
                    {n.fix && <Link href={n.fix.href} className="text-sm font-medium text-indigo-600 hover:text-indigo-700">{n.fix.label} →</Link>}
                  </div>
                </div>
              </div>
            </div>
            {i < nodes.length - 1 && (
              <div className="flex justify-center" aria-hidden="true">
                <svg width="12" height="28"><line x1="6" y1="0" x2="6" y2="28" stroke="#a5b4fc" strokeWidth="2" strokeDasharray="4 4" className="animate-flow" /></svg>
              </div>
            )}
          </li>
        ))}
      </ol>
      <p className="mx-auto mt-6 flex max-w-2xl items-center gap-2 text-xs text-slate-500"><ChatIcon className="h-3.5 w-3.5" /> Change any of these in Settings. Order and safeguards are built into the product.</p>
    </>
  );
}
