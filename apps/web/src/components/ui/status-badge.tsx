import type { AiOutcome, LeadStatus, Priority, QualificationStatus, RecommendedAction, Stage, VoiceCallStatus } from "@/lib/api/types";
import { AI_OUTCOME_LABELS, STAGE_LABELS, STATUS_LABELS, VOICE_CALL_STATUS_LABELS } from "@/lib/format";
import { cx } from "@/components/ui/primitives";
import { Pill, type Tone } from "@/components/ui/data";

const STATUS_TONE: Record<LeadStatus, Tone> = {
  new: "info",
  contacted: "brand",
  engaged: "ai",
  qualified: "success",
  booked: "success",
  completed: "neutral",
  lost: "danger",
  unresponsive: "warning",
  spam: "neutral",
};

export function StatusBadge({ status }: { status: LeadStatus }) {
  return <Pill tone={STATUS_TONE[status] ?? "neutral"}>{STATUS_LABELS[status] ?? status}</Pill>;
}

const QUAL_STYLES: Record<QualificationStatus, string> = {
  pending: "text-slate-500",
  qualified: "text-emerald-700",
  disqualified: "text-rose-700",
};

export function QualificationLabel({ status }: { status: QualificationStatus }) {
  return <span className={cx("text-xs font-medium capitalize", QUAL_STYLES[status])}>{status}</span>;
}

const STAGE_TONE: Record<Stage, Tone> = {
  NEW: "info",
  CONTACTED: "brand",
  QUALIFIED: "success",
  UNQUALIFIED: "neutral",
  URGENT: "danger",
  NEEDS_HUMAN: "warning",
  BOOKING_REQUESTED: "success",
  BOOKED: "success",
  CLOSED: "neutral",
};

export function StageBadge({ stage }: { stage: Stage }) {
  return <Pill tone={STAGE_TONE[stage] ?? "neutral"}>{STAGE_LABELS[stage] ?? stage}</Pill>;
}

const PRIORITY_TONE: Record<Priority, Tone> = { HOT: "danger", WARM: "warning", COLD: "neutral" };
const PRIORITY_LABEL: Record<Priority, string> = { HOT: "Hot", WARM: "Warm", COLD: "Cold" };

/** The lead's priority. The reason (which rule decided it) is the tooltip and the accessible description. */
export function PriorityBadge({ priority, reason }: { priority: Priority | null; reason?: string }) {
  if (!priority) return null;
  const isHot = priority === "HOT";
  return (
    <span title={reason} data-testid="priority-badge" data-priority={priority}>
      <Pill
        tone={PRIORITY_TONE[priority]}
        className={
          isHot
            ? "font-semibold ring-rose-300 bg-rose-50 text-rose-700 shadow-[0_0_8px_rgba(244,63,94,0.25)]"
            : priority === "WARM"
            ? "font-medium ring-amber-300 bg-amber-50 text-amber-800"
            : undefined
        }
      >
        {isHot && <span className="mr-0.5 text-xs" aria-hidden="true">🔥</span>}
        {PRIORITY_LABEL[priority]}
      </Pill>
    </span>
  );
}

const VOICE_STATUS_TONE: Record<VoiceCallStatus, Tone> = {
  ringing: "info",
  in_progress: "ai",
  completed: "success",
  no_answer: "warning",
  busy: "warning",
  failed: "danger",
  transferred: "brand",
  unknown: "neutral",
};

/** Reuses the same Pill/Tone system every other status badge on this page uses - not a second
 * status system, just VoiceCallStatus's own label/tone pair (see status-badge.tsx's other badges). */
export function VoiceCallStatusBadge({ status }: { status: VoiceCallStatus }) {
  return <Pill tone={VOICE_STATUS_TONE[status] ?? "neutral"}>{VOICE_CALL_STATUS_LABELS[status] ?? status}</Pill>;
}

const AI_OUTCOME_TONE: Record<AiOutcome, Tone> = {
  qualified: "success",
  not_qualified: "neutral",
  human_handoff: "warning",
  appointment: "success",
  follow_up_required: "info",
};

export function AiOutcomeBadge({ outcome }: { outcome: AiOutcome | null }) {
  if (!outcome) return <span className="text-xs text-slate-400">—</span>;
  return <Pill tone={AI_OUTCOME_TONE[outcome]}>{AI_OUTCOME_LABELS[outcome] ?? outcome}</Pill>;
}

export const ACTION_LABEL: Record<RecommendedAction, string> = {
  call_now: "Call now",
  reply_now: "Reply now",
  approve_booking: "Approve the booking",
  book_appointment: "Offer an appointment",
  prepare_visit: "Prepare the visit",
  review_or_close: "Review or close",
  await_reply: "Wait for their reply",
  send_follow_up: "Send a follow-up",
  follow_up: "Follow up",
};
