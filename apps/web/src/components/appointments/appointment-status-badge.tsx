import { Pill, type Tone } from "@/components/ui/data";
import { APPOINTMENT_STATUS_LABELS } from "@/lib/format";
import type { AppointmentStatus } from "@/lib/api/types";

const TONE: Record<AppointmentStatus, Tone> = {
  requested: "warning",
  pending: "info",
  confirmed: "success",
  failed: "danger",
  cancelled: "neutral",
  completed: "brand",
  no_show: "neutral",
};

export function AppointmentStatusBadge({ status }: { status: AppointmentStatus }) {
  return <Pill tone={TONE[status]}>{APPOINTMENT_STATUS_LABELS[status]}</Pill>;
}
