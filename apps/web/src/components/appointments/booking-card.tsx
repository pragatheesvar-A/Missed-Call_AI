"use client";

import Link from "next/link";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { AppointmentActions } from "@/components/appointments/appointment-actions";
import { AppointmentStatusBadge } from "@/components/appointments/appointment-status-badge";
import { SlotPicker } from "@/components/appointments/slot-picker";
import { Button, Card, Notice } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { APPOINTMENT_KEYS, useAppointments, useCalendarStatus } from "@/lib/api/hooks";
import type { Appointment } from "@/lib/api/types";
import { formatInZone, isActiveAppointment } from "@/lib/format";

/** The lead's appointment, or a way to book one. "Confirmed" is only shown once the calendar has confirmed. */
export function BookingCard({ leadId, canManage }: { leadId: string; canManage: boolean }) {
  const { mutate } = useSWRConfig();
  const calendar = useCalendarStatus();
  const appointments = useAppointments({ lead_id: leadId, limit: 10, offset: 0 });
  const [picking, setPicking] = useState(false);
  const [slot, setSlot] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const items = appointments.data?.items ?? [];
  const active = items.find((a) => isActiveAppointment(a.status));
  const last = items[0];
  const connected = calendar.data?.connected === true && calendar.data.status === "active";

  async function book() {
    setBusy(true);
    setError(null);
    try {
      await apiFetch<Appointment>("/appointments", { method: "POST", body: { lead_id: leadId, starts_at: slot } });
      setPicking(false);
      setSlot(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
      await mutate((key) => Array.isArray(key) && APPOINTMENT_KEYS.includes(key[0] as string));
    }
  }

  return (
    <Card title="Appointment">
      <div className="space-y-3">
        {active ? (
          <>
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-medium text-slate-900" data-testid="appointment-time">
                {formatInZone(active.starts_at, active.timezone)}
              </p>
              <AppointmentStatusBadge status={active.status} />
            </div>
            <p className="text-xs text-slate-500" data-testid="appointment-note">
              {active.status === "confirmed" && active.calendar_synced && "Confirmed in the calendar."}
              {active.status === "requested" && "Waiting for your approval. The customer has not been told it is booked."}
              {active.status === "pending" && "Waiting for the calendar to confirm."}
            </p>
            <AppointmentActions appointment={active} canManage={canManage} />
          </>
        ) : (
          <>
            {last && (
              <p className="text-xs text-slate-500">
                Last appointment: {formatInZone(last.starts_at, last.timezone)} · <AppointmentStatusBadge status={last.status} />
              </p>
            )}
            {!connected ? (
              <Notice tone="info">
                Connect a calendar in{" "}
                <Link href="/settings" className="font-medium underline">
                  Settings
                </Link>{" "}
                to book appointments.
              </Notice>
            ) : !canManage ? (
              <p className="text-sm text-slate-500">No appointment booked.</p>
            ) : picking ? (
              <>
                {error && <Notice tone="error">{error}</Notice>}
                <SlotPicker leadId={leadId} selected={slot} onSelect={(s) => setSlot(s.start)} />
                <div className="flex gap-2">
                  <Button disabled={!slot} loading={busy} onClick={book}>
                    Book this time
                  </Button>
                  <Button variant="ghost" onClick={() => setPicking(false)}>
                    Cancel
                  </Button>
                </div>
              </>
            ) : (
              <Button variant="secondary" onClick={() => setPicking(true)}>
                Book an appointment
              </Button>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
