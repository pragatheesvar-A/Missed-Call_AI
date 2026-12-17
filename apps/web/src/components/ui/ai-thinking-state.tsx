"use client";

import { SparkleIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";

export type AiProcessPhase =
  | "processing"
  | "qualifying"
  | "checking_calendar"
  | "preparing_response"
  | "handing_over";

const PHASE_LABELS: Record<AiProcessPhase, string> = {
  processing: "AI is processing missed call audio & text...",
  qualifying: "AI is extracting service details & urgency score...",
  checking_calendar: "AI is checking real-time Google Calendar availability...",
  preparing_response: "AI is crafting personalized WhatsApp reply...",
  handing_over: "Handing over conversation to human technician...",
};

interface AiThinkingStateProps {
  phase?: AiProcessPhase;
  customMessage?: string;
  className?: string;
}

export function AiThinkingState({
  phase = "processing",
  customMessage,
  className,
}: AiThinkingStateProps) {
  const text = customMessage || PHASE_LABELS[phase] || "AI is processing...";

  return (
    <div
      className={cx(
        "inline-flex items-center gap-2.5 rounded-xl border border-violet-200/80 bg-gradient-to-r from-violet-50/90 via-indigo-50/60 to-purple-50/40 px-3.5 py-2 text-xs font-medium text-violet-900 shadow-sm transition-all duration-200",
        className
      )}
      role="status"
      aria-live="polite"
    >
      <span className="relative flex h-5 w-5 shrink-0 items-center justify-center rounded-lg bg-violet-600 text-white shadow-sm">
        <SparkleIcon className="h-3 w-3 animate-spin" style={{ animationDuration: "3s" }} />
        <span className="absolute -inset-0.5 rounded-xl border border-violet-400 opacity-60 animate-ping" />
      </span>

      <span className="truncate">{text}</span>

      {/* Kinetic Typing Dots Animation */}
      <span className="flex items-center gap-0.5 pl-0.5 text-violet-600" aria-hidden="true">
        <span className="h-1.5 w-1.5 rounded-full bg-violet-600 animate-typing" style={{ animationDelay: "0ms" }} />
        <span className="h-1.5 w-1.5 rounded-full bg-violet-600 animate-typing" style={{ animationDelay: "200ms" }} />
        <span className="h-1.5 w-1.5 rounded-full bg-violet-600 animate-typing" style={{ animationDelay: "400ms" }} />
      </span>
    </div>
  );
}
