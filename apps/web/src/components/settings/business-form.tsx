"use client";

import { useState, type FormEvent } from "react";
import { Button, Card, Field, Input, Notice, Select } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import type { Business, BusinessUpdate, Industry } from "@/lib/api/types";
import { INDUSTRY_LABELS } from "@/lib/format";
import { blankToNull, isValidE164, isValidEmail } from "@/lib/validation";

export function BusinessForm({
  business,
  canEdit,
  onSaved,
}: {
  business: Business;
  canEdit: boolean;
  onSaved: (b: Business) => void;
}) {
  const [name, setName] = useState(business.name);
  const [industry, setIndustry] = useState<Industry>(business.industry);
  const [phone, setPhone] = useState(business.owner_phone ?? "");
  const [email, setEmail] = useState(business.owner_email ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setMessage(null);
    if (!name.trim()) return setMessage({ tone: "error", text: "Business name is required." });
    if (phone.trim() && !isValidE164(phone)) {
      return setMessage({ tone: "error", text: "Phone must be in international format, e.g. +919876543210." });
    }
    if (email.trim() && !isValidEmail(email)) {
      return setMessage({ tone: "error", text: "Enter a valid email address." });
    }
    setBusy(true);
    const body: BusinessUpdate = {
      name: name.trim(),
      industry,
      owner_phone: blankToNull(phone),
      owner_email: blankToNull(email),
    };
    try {
      onSaved(await apiFetch<Business>("/businesses/current", { method: "PATCH", body }));
      setMessage({ tone: "success", text: "Business profile saved." });
    } catch (error) {
      setMessage({ tone: "error", text: describeError(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Business profile" description="Shown to your team and used in customer messages.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Business name" htmlFor="biz-name">
            <Input id="biz-name" value={name} onChange={(e) => setName(e.target.value)} disabled={!canEdit} maxLength={200} />
          </Field>
          <Field label="Industry" htmlFor="biz-industry">
            <Select id="biz-industry" value={industry} onChange={(e) => setIndustry(e.target.value as Industry)} disabled={!canEdit}>
              {Object.entries(INDUSTRY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Owner mobile" htmlFor="biz-phone" hint="International format. New-lead alerts go here.">
            <Input id="biz-phone" type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} disabled={!canEdit} placeholder="+919876543210" />
          </Field>
          <Field label="Owner email" htmlFor="biz-email">
            <Input id="biz-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} disabled={!canEdit} />
          </Field>
        </div>
        <p className="text-xs text-slate-500">
          Business ID: <code className="select-all rounded bg-slate-100 px-1 py-0.5 font-mono text-slate-700">{business.id}</code>{" "}
          (needed when connecting a telephony provider)
        </p>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        {canEdit && (
          <Button type="submit" loading={busy}>
            Save profile
          </Button>
        )}
      </form>
    </Card>
  );
}
