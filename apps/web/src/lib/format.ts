import type { AppointmentStatus, Industry, Lead, LeadStatus, Stage } from "@/lib/api/types";

export function formatPhone(e164: string): string {
  const us = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(e164);
  if (us) return `+1 (${us[1]}) ${us[2]}-${us[3]}`;
  const india = /^\+91(\d{5})(\d{5})$/.exec(e164);
  if (india) return `+91 ${india[1]} ${india[2]}`;
  return e164;
}

export function leadName(lead: Pick<Lead, "customer_name" | "customer">): string {
  return lead.customer_name || lead.customer.name || formatPhone(lead.customer.phone);
}

export function timeAgo(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "—";
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}

export function formatDateTime(iso: string | null | undefined): string {
  return iso
    ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : "—";
}

export const STATUS_LABELS: Record<LeadStatus, string> = {
  new: "New",
  contacted: "Contacted",
  engaged: "Engaged",
  qualified: "Qualified",
  booked: "Booked",
  completed: "Completed",
  lost: "Lost",
  unresponsive: "Unresponsive",
  spam: "Spam",
};
export const LEAD_STATUSES = Object.keys(STATUS_LABELS) as LeadStatus[];

export const INDUSTRY_LABELS: Record<Industry, string> = {
  ac_service: "AC service",
  plumbing: "Plumbing",
  electrical: "Electrical",
  appliance_repair: "Appliance repair",
  other: "Other",
};

export const SOURCE_LABELS: Record<string, string> = {
  missed_call: "Missed call",
  inbound_message: "Inbound message",
  manual: "Manual",
};

export const STAGE_LABELS: Record<Stage, string> = {
  NEW: "New",
  CONTACTED: "Contacted",
  QUALIFIED: "Qualified",
  UNQUALIFIED: "Unqualified",
  URGENT: "Urgent",
  NEEDS_HUMAN: "Needs a person",
  BOOKING_REQUESTED: "Booking requested",
  BOOKED: "Booked",
  CLOSED: "Closed",
};
export const STAGES = Object.keys(STAGE_LABELS) as Stage[];

/** Shows an instant in the business's time zone (falls back to the browser zone if the name is unknown). */
export function formatInZone(iso: string, timeZone: string): string {
  const date = new Date(iso);
  const options: Intl.DateTimeFormatOptions = {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  };
  try {
    return new Intl.DateTimeFormat("en-GB", { ...options, timeZone }).format(date);
  } catch {
    return new Intl.DateTimeFormat("en-GB", options).format(date);
  }
}

export const APPOINTMENT_STATUS_LABELS: Record<AppointmentStatus, string> = {
  requested: "Awaiting approval",
  pending: "Booking…",
  confirmed: "Confirmed",
  failed: "Failed",
  cancelled: "Cancelled",
  completed: "Completed",
  no_show: "No-show",
};
export const APPOINTMENT_STATUSES = Object.keys(APPOINTMENT_STATUS_LABELS) as AppointmentStatus[];
export const isActiveAppointment = (status: AppointmentStatus): boolean =>
  status === "requested" || status === "pending" || status === "confirmed";

/** Why a WhatsApp follow-up was (or was not) sent after a missed call, in plain language. */
export const FOLLOWUP_LABELS: Record<string, string> = {
  queued: "WhatsApp follow-up sent",
  existing_conversation: "Already in conversation",
  skipped_consent_not_confirmed: "No message: caller consent not confirmed in Settings",
  skipped_assistant_disabled: "No message: assistant is off",
  skipped_not_whatsapp_capable: "No message: not a mobile number",
  skipped_opted_out: "No message: customer opted out",
  skipped_recent_followup: "No message: messaged in the last 24 h",
  skipped_no_caller_id: "No message: caller number hidden",
};
export const followupLabel = (code: string | null): string => (code ? (FOLLOWUP_LABELS[code] ?? code) : "—");

export const CALL_STATUS_LABELS: Record<string, string> = {
  missed: "Missed",
  no_answer: "Not answered",
  busy: "Line busy",
  completed: "Answered",
  answered: "In progress",
  ringing: "Ringing",
  failed: "Failed",
  unknown: "Unknown",
};

/** app.integrations.voice.base.VoiceCallStatus - a distinct enum from the telephony CallStatus
 * above (voice calls the AI itself answers vs. a missed-call webhook), so it gets its own label
 * table rather than being folded into CALL_STATUS_LABELS. */
export const VOICE_CALL_STATUS_LABELS: Record<string, string> = {
  ringing: "Calling",
  in_progress: "In progress",
  completed: "Completed",
  no_answer: "Not answered",
  busy: "Line busy",
  failed: "Failed",
  transferred: "Transferred",
  unknown: "Unknown",
};

/** app.services.voice.analytics.AiOutcome. */
export const AI_OUTCOME_LABELS: Record<string, string> = {
  qualified: "Qualified",
  not_qualified: "Not qualified",
  human_handoff: "Human handoff",
  appointment: "Appointment",
  follow_up_required: "Follow-up required",
};

/** Formats an amount held in the currency's smallest unit (paise for INR) for display. */
export function formatMoney(minorUnits: number, currency = "INR"): string {
  const whole = minorUnits % 100 === 0; // whole rupees have no decimals: "₹1,500", not "₹1,500.00"
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(minorUnits / 100);
}

export const FEATURE_LABELS: Record<string, string> = {
  calendar_booking: "Calendar booking",
  custom_ai_persona: "Custom assistant persona",
};
