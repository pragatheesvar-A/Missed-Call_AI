"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { LiveDot } from "@/components/ui/data";
import { CheckIcon, ClockIcon, PhoneIcon, SparkleIcon } from "@/components/ui/icons";
import { Card, Notice, linkButton } from "@/components/ui/primitives";
import { useSettings, useVoiceStatus } from "@/lib/api/hooks";

const ALWAYS_ON = [
  "Hands over to a person when a customer asks, in an emergency, or when it is unsure",
  "Confirms an appointment only after your calendar confirms it",
  "Never invents prices, availability or business information",
];

/**
 * The "AI Voice" settings section (Phase I). Deliberately shows only what the backend actually
 * supports today: the same ai_enabled toggle, working hours and booking settings the text
 * assistant already uses (voice reuses the identical BusinessSettings row - see Phases D-H), plus
 * the real connection state from GET /voice/status. Fields the backend has no column for yet -
 * a distinct AI name, a TTS voice choice, a custom greeting, a maximum call duration, a
 * dedicated after-hours message - are named here as not yet configurable rather than shown as
 * working controls, per "only backend-supported fields."
 */
export function VoiceSettingsCard() {
  const status = useVoiceStatus();
  const settings = useSettings();

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <PhoneIcon className="h-4 w-4 text-indigo-600" /> AI Voice
            </p>
            {status.data ? (
              <p className={`mt-1 flex items-center gap-1.5 text-sm font-medium ${status.data.active ? "text-emerald-700" : status.data.configured ? "text-amber-700" : "text-slate-500"}`}>
                <LiveDot tone={status.data.active ? "success" : "warning"} />
                {status.data.active ? "Active" : status.data.configured ? "Disabled" : "Setup required"}
              </p>
            ) : (
              <p className="mt-1 text-sm text-slate-400">Checking…</p>
            )}
          </div>
          {status.data && !status.data.configured && (
            <Link href="/help" className={linkButton("primary")}>
              Complete Setup
            </Link>
          )}
        </div>
        {status.data && !status.data.active && (
          <div className="mt-4">
            <Notice tone="info">
              {status.data.reason === "no_voice_number"
                ? "No AI voice number is connected to this business yet. Contact support to connect one."
                : "The AI assistant is paused (see below), so calls to your AI voice number will not be answered automatically."}
            </Notice>
          </div>
        )}
      </Card>

      <Card title="Voice call settings" description="AI Voice reuses the same assistant, working hours and booking settings as your chat assistant below - one set of rules, every channel.">
        <div className="space-y-3 text-sm">
          <Row label="Enable AI Voice" value={settings.data ? (settings.data.ai_enabled ? "On" : "Off") : undefined} hint="Shares the “AI assistant” toggle in the AI assistant section below." />
          <Row label="Language" value={settings.data?.language ?? undefined} />
          <Row label="Working hours" value="Set in the Working hours section" hint="The AI only offers appointment times inside these hours." />
          <Row
            label="Appointment booking"
            value={settings.data ? (settings.data.auto_confirm_appointments ? "Confirmed automatically" : "You approve each request") : undefined}
          />
          <Row label="Human handoff" value="Always on" hint="Cannot be turned off - see built-in safeguards." icon={<CheckIcon className="h-3.5 w-3.5" />} />
        </div>
      </Card>

      <Card title="Not yet configurable" description="These are on our roadmap; the backend has no setting for them yet, so nothing here would actually change what your AI receptionist does.">
        <ul className="space-y-2 text-sm text-slate-500">
          {["A separate AI name", "Choice of voice (text-to-speech)", "A custom greeting for calls", "Maximum call duration", "A distinct after-hours voice message"].map((f) => (
            <li key={f} className="flex items-start gap-2">
              <ClockIcon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-300" /> {f}
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Built-in safeguards" description="These are always on for every voice call. They cannot be turned off.">
        <ul className="space-y-2.5 text-sm text-slate-700">
          {ALWAYS_ON.map((r) => (
            <li key={r} className="flex items-start gap-2.5">
              <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
                <SparkleIcon className="h-3 w-3" />
              </span>
              {r}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

function Row({ label, value, hint, icon }: { label: string; value: string | undefined; hint?: string; icon?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line pb-3 last:border-0 last:pb-0">
      <div>
        <p className="font-medium text-slate-800">{label}</p>
        {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
      </div>
      <p className="flex shrink-0 items-center gap-1.5 text-right font-medium text-slate-700">
        {icon} {value ?? "—"}
      </p>
    </div>
  );
}
