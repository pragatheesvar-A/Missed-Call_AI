"use client";

import Link from "next/link";
import { CheckIcon, CogIcon, CalendarIcon, PhoneMissedIcon, SparkleIcon, XIcon, ArrowRightIcon, ChatIcon } from "@/components/ui/icons";
import { useCalendarStatus, useSettings, useTelephony, useWhatsAppStatus } from "@/lib/api/hooks";
import { devToolsEnabled } from "@/lib/env";

interface ChecklistItem {
  id: string;
  icon: typeof CogIcon;
  title: string;
  description: string;
  href: string;
  checkFn: () => boolean | undefined;
}

interface FirstRunChecklistProps {
  onDismiss: () => void;
}

/**
 * A persistent first-run checklist that surfaces in the dashboard until all steps are complete.
 * Shows each key setup task with its live connection status from real API data.
 */
export function FirstRunChecklist({ onDismiss }: FirstRunChecklistProps) {
  const settings = useSettings();
  const wa = useWhatsAppStatus();
  const tel = useTelephony();
  const cal = useCalendarStatus();

  const aiEnabled = settings.data?.ai_enabled;
  const hasServices = (settings.data?.services?.length ?? 0) > 0;
  const waConnected = wa.data?.channel?.status === "active" || (wa.data?.provider === "simulated" && !!wa.data?.enabled);
  const telConnected = (tel.data?.numbers?.length ?? 0) > 0;
  const calConnected = !!cal.data?.connected;

  const CHECKLIST: ChecklistItem[] = [
    {
      id: "services",
      icon: SparkleIcon,
      title: "Tell the AI what you offer",
      description: "Add your services so the AI only offers what you actually do.",
      href: "/settings?tab=services",
      checkFn: () => hasServices,
    },
    {
      id: "ai",
      icon: SparkleIcon,
      title: "Turn on the AI Receptionist",
      description: "Let the AI reply to customers when you miss a call.",
      href: "/settings?tab=ai",
      checkFn: () => aiEnabled,
    },
    {
      id: "whatsapp",
      icon: ChatIcon,
      title: "Connect WhatsApp",
      description: "The AI sends messages through your WhatsApp number.",
      href: "/settings?tab=messaging",
      checkFn: () => waConnected,
    },
    {
      id: "phone",
      icon: PhoneMissedIcon,
      title: "Link your business phone",
      description: "MissedCall AI detects missed calls from this number.",
      href: "/settings?tab=messaging",
      checkFn: () => telConnected,
    },
    {
      id: "calendar",
      icon: CalendarIcon,
      title: "Connect Google Calendar",
      description: "Appointments are confirmed only when your calendar says yes.",
      href: "/settings?tab=calendar",
      checkFn: () => calConnected,
    },
  ];

  const doneCount = CHECKLIST.filter((item) => item.checkFn()).length;
  const allDone = doneCount === CHECKLIST.length;

  if (allDone) return null;

  return (
    <div className="relative rounded-2xl border border-indigo-200/60 bg-gradient-to-br from-indigo-50/80 via-white to-violet-50/50 p-5 shadow-lift">
      {/* Dismiss */}
      <button
        onClick={onDismiss}
        aria-label="Dismiss setup checklist"
        className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition"
      >
        <XIcon className="h-4 w-4" />
      </button>

      {/* Header */}
      <div className="flex items-center gap-3 mb-1">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
          <SparkleIcon className="h-5 w-5" />
        </div>
        <div className="flex-1 min-w-0 pr-8">
          <h3 className="font-semibold text-slate-900">Finish setting up MissedCall AI</h3>
          <p className="text-sm text-slate-500 mt-0.5">{doneCount} of {CHECKLIST.length} steps complete</p>
        </div>
      </div>

      {/* Progress bar */}
      <div className="mb-4 h-1.5 rounded-full bg-slate-200 mt-3" role="progressbar" aria-valuenow={doneCount} aria-valuemin={0} aria-valuemax={CHECKLIST.length}>
        <div
          className="h-1.5 rounded-full bg-indigo-600 transition-[width] duration-700"
          style={{ width: `${(doneCount / CHECKLIST.length) * 100}%` }}
        />
      </div>

      {/* Finished steps stay out of the way: one line, not a row each */}
      {doneCount > 0 && (
        <p className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-emerald-700">
          {CHECKLIST.filter((item) => item.checkFn()).map((item) => (
            <span key={item.id} className="inline-flex items-center gap-1">
              <CheckIcon className="h-3.5 w-3.5" /> {item.title}
            </span>
          ))}
        </p>
      )}

      {/* Only what is still to do */}
      <ul className="grid grid-cols-1 gap-2 md:grid-cols-2 [&>li]:min-w-0">
        {CHECKLIST.filter((item) => !item.checkFn()).map((item) => {
          const Icon = item.icon;
          return (
            <li key={item.id}>
              <Link
                href={item.href}
                className="group flex items-center gap-3 rounded-xl border border-slate-200/80 bg-white px-3.5 py-2.5 transition-all hover:border-indigo-200 hover:bg-indigo-50/30 hover:shadow-sm"
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500 transition-colors group-hover:bg-indigo-100 group-hover:text-indigo-600">
                  <Icon className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-800">{item.title}</p>
                  <p className="mt-0.5 truncate text-xs text-slate-500">{item.description}</p>
                </div>
                <ArrowRightIcon className="h-4 w-4 shrink-0 text-slate-300 transition-colors group-hover:text-indigo-400" />
              </Link>
            </li>
          );
        })}
      </ul>

      {devToolsEnabled && (
        <p className="mt-3 text-center text-xs text-slate-400">
          Using the <span className="font-medium text-violet-500">simulated</span> channel — WhatsApp and phone are optional for testing.
        </p>
      )}
    </div>
  );
}
