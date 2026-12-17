"use client";

import { useState } from "react";
import { MicIcon, PhoneIcon, SparkleIcon, UserCheckIcon, UsersIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";

export type VoiceState = "idle" | "listening" | "thinking" | "speaking" | "completed" | "human_handoff";

interface VoiceStateConfig {
  label: string;
  badge: string;
  badgeTone: string;
  icon: typeof MicIcon;
  description: string;
  color: string;
  glow: string;
  waveHeights: number[];
  speedMs: number;
}

const VOICE_STATES: Record<VoiceState, VoiceStateConfig> = {
  idle: {
    label: "Idle / Standby",
    badge: "READY",
    badgeTone: "bg-slate-100 text-slate-700 ring-slate-300",
    icon: MicIcon,
    description: "AI Voice Assistant is active and listening for incoming missed calls.",
    color: "bg-slate-500",
    glow: "shadow-none",
    waveHeights: [8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8],
    speedMs: 2000,
  },
  listening: {
    label: "Listening",
    badge: "LISTENING",
    badgeTone: "bg-sky-500/10 text-sky-700 ring-sky-500/30",
    icon: MicIcon,
    description: "Customer is speaking: extracting service details, issue, and location...",
    color: "bg-sky-500",
    glow: "shadow-[0_0_20px_rgba(14,165,233,0.35)]",
    waveHeights: [12, 28, 16, 36, 22, 40, 18, 32, 24, 14, 26, 10],
    speedMs: 800,
  },
  thinking: {
    label: "AI Processing",
    badge: "THINKING",
    badgeTone: "bg-violet-500/10 text-violet-700 ring-violet-500/30",
    icon: SparkleIcon,
    description: "AI is analyzing intent, checking Google Calendar slots, and matching service rules...",
    color: "bg-violet-600",
    glow: "shadow-[0_0_24px_rgba(124,58,237,0.45)]",
    waveHeights: [20, 16, 24, 18, 30, 22, 34, 20, 26, 16, 28, 18],
    speedMs: 600,
  },
  speaking: {
    label: "Speaking",
    badge: "AI RESPONDING",
    badgeTone: "bg-emerald-500/10 text-emerald-700 ring-emerald-500/30",
    icon: PhoneIcon,
    description: "AI receptionist is speaking naturally with the customer over voice stream...",
    color: "bg-emerald-500",
    glow: "shadow-[0_0_24px_rgba(16,185,129,0.4)]",
    waveHeights: [14, 38, 26, 44, 18, 32, 42, 20, 36, 12, 24, 16],
    speedMs: 700,
  },
  completed: {
    label: "Completed",
    badge: "QUALIFIED & BOOKED",
    badgeTone: "bg-emerald-500/10 text-emerald-800 ring-emerald-500/30",
    icon: UserCheckIcon,
    description: "Call complete! Lead qualified, appointment booked & synced to Google Calendar.",
    color: "bg-emerald-600",
    glow: "shadow-[0_0_16px_rgba(16,185,129,0.25)]",
    waveHeights: [10, 14, 12, 16, 14, 18, 14, 16, 12, 14, 10, 8],
    speedMs: 1400,
  },
  human_handoff: {
    label: "Human Handoff",
    badge: "TRANSFERRED TO STAFF",
    badgeTone: "bg-amber-500/10 text-amber-800 ring-amber-500/30",
    icon: UsersIcon,
    description: "Complex request detected. AI seamlessly handed off call to live technician.",
    color: "bg-amber-500",
    glow: "shadow-[0_0_20px_rgba(245,158,11,0.4)]",
    waveHeights: [24, 18, 32, 20, 26, 14, 36, 22, 16, 30, 18, 12],
    speedMs: 1000,
  },
};

interface AiVoiceWaveformProps {
  initialState?: VoiceState;
  interactive?: boolean;
  className?: string;
}

export function AiVoiceWaveform({
  initialState = "speaking",
  interactive = true,
  className,
}: AiVoiceWaveformProps) {
  const [state, setState] = useState<VoiceState>(initialState);
  const cfg = VOICE_STATES[state];
  const Icon = cfg.icon;

  return (
    <div
      className={cx(
        "relative rounded-2xl border border-line bg-gradient-to-b from-white to-slate-50/50 p-5 shadow-card transition-all duration-300",
        className
      )}
      aria-label="AI Voice activity state and real-time audio visualizer"
    >
      {/* Header & Status Indicator */}
      <div className="flex items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-3">
          <div
            className={cx(
              "relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-white transition-all duration-300",
              cfg.color,
              cfg.glow
            )}
          >
            <Icon className="h-5 w-5 animate-pulse-subtle" />
            {(state === "listening" || state === "thinking" || state === "speaking") && (
              <span className="absolute -inset-1 rounded-2xl border border-current opacity-40 animate-ping" />
            )}
          </div>
          <div>
            <p className="text-sm font-semibold text-slate-900">{cfg.label}</p>
            <p className="text-xs text-slate-500 line-clamp-1">{cfg.description}</p>
          </div>
        </div>
        <span
          className={cx(
            "rounded-full px-2.5 py-1 text-[11px] font-semibold tracking-wide ring-1 ring-inset transition-colors",
            cfg.badgeTone
          )}
        >
          {cfg.badge}
        </span>
      </div>

      {/* Animated Sound Waveform Bars */}
      <div className="flex h-16 items-center justify-center gap-1.5 rounded-xl border border-line bg-slate-900/95 px-4 py-2 text-white">
        {cfg.waveHeights.map((h, idx) => (
          <span
            key={idx}
            className={cx(
              "w-1.5 rounded-full transition-all duration-300 soundwave-bar",
              cfg.color
            )}
            style={{
              height: `${h}px`,
              animationDuration: `${cfg.speedMs}ms`,
              animationDelay: `${(idx % 4) * 150}ms`,
            }}
          />
        ))}
      </div>

      {/* Interactive State Selector Controls */}
      {interactive && (
        <div className="mt-4 border-t border-line pt-3">
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Simulate AI Voice Activity States:
          </p>
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="AI Voice States">
            {(Object.keys(VOICE_STATES) as VoiceState[]).map((st) => (
              <button
                key={st}
                type="button"
                role="tab"
                aria-selected={state === st}
                onClick={() => setState(st)}
                className={cx(
                  "rounded-lg px-2.5 py-1 text-xs font-medium transition-all duration-150",
                  state === st
                    ? "bg-slate-900 text-white shadow-sm ring-1 ring-slate-800"
                    : "bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900 border border-slate-200"
                )}
              >
                {VOICE_STATES[st].label.split(" ")[0]}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
