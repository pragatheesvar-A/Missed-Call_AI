"use client";

import Link from "next/link";
import { LiveDot } from "@/components/ui/data";
import { Card, ErrorState, LoadingBlock, linkButton } from "@/components/ui/primitives";
import { AiVoiceWaveform } from "@/components/ui/ai-voice-waveform";
import { AiOrb3d } from "@/components/ui/ai-orb-3d";
import { useVoiceCalls } from "@/lib/api/hooks";

/** AI Voice summary card for the main dashboard enhanced with Phase 11 interactive visualizers. */
export function VoiceCard() {
  const calls = useVoiceCalls(25, 0);
  const items = calls.data?.items ?? [];
  const live = items.filter((c) => c.status === "ringing" || c.status === "in_progress");

  return (
    <Card
      title="AI Voice Receptionist"
      description={live.length > 0 ? "Live AI Activity in progress" : "Real-time AI voice stream & receptionist state"}
      actions={
        <Link href="/ai-voice" className={linkButton("secondary")}>
          View AI Calls
        </Link>
      }
    >
      {calls.isLoading ? (
        <LoadingBlock rows={2} />
      ) : calls.error ? (
        <ErrorState error={calls.error} onRetry={() => { void calls.mutate(); }} />
      ) : (
        <div className="space-y-5">
          {/* Top Live Indicator */}
          {live.length > 0 && (
            <p className="flex items-center gap-1.5 text-xs font-medium text-violet-700">
              <LiveDot tone="ai" pulse /> {live.length} call{live.length === 1 ? "" : "s"} currently in progress
            </p>
          )}

          {/* Interactive AI Waveform & Voice State Visualizer */}
          <div className="grid items-center gap-4 lg:grid-cols-4">
            <div className="hidden items-center justify-center lg:flex">
              <AiOrb3d size={130} />
            </div>
            <div className="lg:col-span-3">
              <AiVoiceWaveform initialState={live.length > 0 ? "speaking" : "idle"} />
            </div>
          </div>

          {/* Stat summary grid */}
          <div className="grid grid-cols-2 gap-3 text-center sm:grid-cols-4">
            <Stat label="AI Calls" value={items.length} />
            <Stat label="Completed" value={items.filter((c) => c.status === "completed" || c.status === "transferred").length} />
            <Stat label="Human Handoffs" value={items.filter((c) => c.human_transfer).length} />
            <Stat label="Appointments" value={items.filter((c) => c.appointment_outcome && ["confirmed", "requested", "pending"].includes(c.appointment_outcome)).length} />
          </div>
        </div>
      )}
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg bg-slate-50 px-2 py-3 border border-slate-200/60">
      <p className="tnum text-xl font-semibold text-slate-900">{value}</p>
      <p className="mt-0.5 text-xs text-slate-500">{label}</p>
    </div>
  );
}
