"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { SlotPicker } from "@/components/appointments/slot-picker";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { APPOINTMENT_KEYS } from "@/lib/api/hooks";
import type { Appointment } from "@/lib/api/types";
import { formatInZone, isActiveAppointment } from "@/lib/format";

type Mode = "idle" | "reschedule" | "cancel";

/** Confirm / reschedule / cancel. Every change goes through the backend, which talks to the calendar. */
export function AppointmentActions({
  appointment,
  canManage = true,
  onChanged,
}: {
  appointment: Appointment;
  canManage?: boolean;
  onChanged?: (a: Appointment) => void;
}) {
  const { mutate } = useSWRConfig();
  const [mode, setMode] = useState<Mode>("idle");
  const [slot, setSlot] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [notify, setNotify] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!canManage || !isActiveAppointment(appointment.status)) return null;

  async function run(action: "confirm" | "reschedule" | "cancel", body?: unknown) {
    setBusy(true);
    setError(null);
    try {
      const updated = await apiFetch<Appointment>(`/appointments/${appointment.id}/${action}`, {
        method: "POST",
        body: body ?? {},
      });
      setMode("idle");
      setSlot(null);
      onChanged?.(updated);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
      await mutate((key) => Array.isArray(key) && APPOINTMENT_KEYS.includes(key[0] as string));
    }
  }

  return (
    <div className="space-y-3">
      {error && <Notice tone="error">{error}</Notice>}
      {mode === "idle" && (
        <div className="flex flex-wrap gap-2">
          {appointment.status === "requested" && (
            <Button loading={busy} onClick={() => run("confirm")}>
              Approve &amp; add to calendar
            </Button>
          )}
          <Button variant="secondary" onClick={() => setMode("reschedule")}>
            Reschedule
          </Button>
          <Button variant="secondary" onClick={() => setMode("cancel")}>
            Cancel
          </Button>
        </div>
      )}
      {mode === "reschedule" && (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">
            Now: {formatInZone(appointment.starts_at, appointment.timezone)}. Choose a new time:
          </p>
          <SlotPicker leadId={appointment.lead_id} selected={slot} onSelect={(s) => setSlot(s.start)} />
          <div className="flex gap-2">
            <Button disabled={!slot} loading={busy} onClick={() => run("reschedule", { starts_at: slot })}>
              Move appointment
            </Button>
            <Button variant="ghost" onClick={() => setMode("idle")}>
              Keep current time
            </Button>
          </div>
        </div>
      )}
      {mode === "cancel" && (
        <div className="space-y-3">
          <Field label="Reason (optional)" htmlFor={`cancel-${appointment.id}`}>
            <Input id={`cancel-${appointment.id}`} value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Customer called to cancel" />
          </Field>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Common cancellation reasons">
            {["Customer cancelled", "Out of service area", "Technician unavailable", "Duplicate booking"].map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => setReason(chip)}
                className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100 transition-colors"
              >
                {chip}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
            <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" />
            Tell the customer
          </label>
          <div className="flex gap-2 pt-1">
            <Button
              variant="danger"
              loading={busy}
              onClick={() => run("cancel", { reason: reason.trim() || null, notify_customer: notify })}
            >
              Cancel appointment
            </Button>
            <Button variant="ghost" onClick={() => setMode("idle")}>
              Back
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
