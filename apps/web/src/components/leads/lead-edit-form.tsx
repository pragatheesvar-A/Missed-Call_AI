"use client";

import { useState, type FormEvent } from "react";
import { useSWRConfig } from "swr";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import type { Lead, LeadUpdate } from "@/lib/api/types";
import { blankToNull } from "@/lib/validation";

export interface SaveMessage {
  tone: "success" | "error";
  text: string;
}

/**
 * The parent re-mounts this form when an editable field changes on the server (e.g. the AI fills
 * one in), so the save confirmation lives in the parent and survives the re-mount.
 */
export function LeadEditForm({
  lead,
  message,
  onMessage,
}: {
  lead: Lead;
  message: SaveMessage | null;
  onMessage: (m: SaveMessage | null) => void;
}) {
  const { mutate } = useSWRConfig();
  const [name, setName] = useState(lead.customer_name ?? "");
  const [service, setService] = useState(lead.service_type ?? "");
  const [location, setLocation] = useState(lead.location ?? "");
  const [date, setDate] = useState(lead.preferred_date ?? "");
  const [time, setTime] = useState(lead.preferred_time ?? "");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    onMessage(null);
    const body: LeadUpdate = {
      customer_name: blankToNull(name),
      service_type: blankToNull(service),
      location: blankToNull(location),
      preferred_date: blankToNull(date),
      preferred_time: blankToNull(time),
    };
    try {
      const updated = await apiFetch<Lead>(`/leads/${lead.id}`, { method: "PATCH", body });
      await mutate([`/leads/${lead.id}`, null], updated, { revalidate: false });
      onMessage({ tone: "success", text: "Saved." });
    } catch (error) {
      onMessage({ tone: "error", text: describeError(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Customer name" htmlFor="customer_name">
          <Input id="customer_name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Service required" htmlFor="service_type">
          <Input id="service_type" value={service} onChange={(e) => setService(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Location" htmlFor="location">
          <Input id="location" value={location} onChange={(e) => setLocation(e.target.value)} maxLength={500} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Preferred date" htmlFor="preferred_date">
            <Input id="preferred_date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Preferred time" htmlFor="preferred_time">
            <Input id="preferred_time" value={time} onChange={(e) => setTime(e.target.value)} maxLength={100} placeholder="e.g. morning" />
          </Field>
        </div>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <Button type="submit" loading={busy}>
        Save details
      </Button>
    </form>
  );
}
