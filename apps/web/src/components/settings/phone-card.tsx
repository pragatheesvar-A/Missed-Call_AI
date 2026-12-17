"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Button, Card, Field, Input, LoadingBlock, Notice, Textarea, cx } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { useCalls, useTelephony } from "@/lib/api/hooks";
import type { CallRecord, FollowupConsent, TelephonyNumber, TelephonyStatus } from "@/lib/api/types";
import { getEnv } from "@/lib/env";
import { CALL_STATUS_LABELS, followupLabel, formatDateTime, formatPhone } from "@/lib/format";

/** Connects the business's telephony number and controls automatic WhatsApp follow-up of missed calls.
 *  Provider credentials are server environment variables and never appear here. */
export function PhoneCard({ canEdit }: { canEdit: boolean }) {
  const { data, error, isLoading, mutate } = useTelephony();
  if (isLoading)
    return (
      <Card title="Phone & missed calls">
        <LoadingBlock />
      </Card>
    );
  if (error || !data)
    return (
      <Card title="Phone & missed calls">
        <Notice tone="error">{describeError(error)}</Notice>
      </Card>
    );
  return <PhoneForm status={data} canEdit={canEdit} onChanged={() => mutate()} />;
}

function PhoneForm({ status, canEdit, onChanged }: { status: TelephonyStatus; canEdit: boolean; onChanged: () => void }) {
  const number: TelephonyNumber | undefined = status.numbers[0];
  const exotel = status.providers.find((p) => p.name === "exotel");
  const [phone, setPhone] = useState(number?.phone ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  let webhook = "/api/webhooks/telephony/exotel";
  try {
    webhook = `${getEnv().apiBaseUrl}${webhook}`;
  } catch {
    // env not available (tests): show the path only
  }

  async function run(fn: () => Promise<void>, ok: string) {
    setBusy(true);
    setMessage(null);
    try {
      await fn();
      setMessage({ tone: "success", text: ok });
      onChanged();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (phone.trim().length < 5) return setMessage({ tone: "error", text: "Enter the number your provider reports calls on." });
    return run(() => apiFetch("/integrations/telephony/number", { method: "PUT", body: { phone: phone.trim(), provider: "exotel" } }).then(() => undefined), "Number saved.");
  };

  return (
    <Card title="Phone & missed calls" description="A missed call on this number becomes a lead in your dashboard.">
      <div className="space-y-4">
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        {exotel && !exotel.configured && (
          <Notice tone="info">Exotel is not configured on the server yet (EXOTEL_WEBHOOK_TOKEN). Missed calls cannot be received until it is.</Notice>
        )}

        {number && number.status === "pending" && (
          <Notice tone="info">
            <span data-testid="tel-pending">Waiting for approval.</span> We check that this number belongs to your business before missed calls on it are used. Calls to it are ignored until it is approved.
          </Notice>
        )}
        {number && number.status === "disabled" && <Notice tone="error">This number is switched off. Missed calls on it are ignored. Contact support to turn it back on.</Notice>}

        <form onSubmit={save} className="space-y-2" noValidate>
          <Field label="Your Exotel number (ExoPhone)" htmlFor="tel-number" hint="Any format, e.g. 080 4123 4567. Stored as +91…">
            <Input id="tel-number" inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} disabled={!canEdit} />
          </Field>
          {canEdit && (
            <div className="flex gap-2">
              <Button type="submit" loading={busy}>
                {number ? "Save number" : "Connect number"}
              </Button>
              {number && (
                <Button variant="secondary" loading={busy} onClick={() => run(() => apiFetch(`/integrations/telephony/number/${number.id}`, { method: "DELETE" }).then(() => undefined), "Number removed.")}>
                  Remove
                </Button>
              )}
            </div>
          )}
        </form>

        <ConsentBlock consent={status.consent} messagingEnabled={status.messaging_enabled} canEdit={canEdit} busy={busy} run={run} />

        <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <p className="font-medium text-slate-800">Webhook to set in Exotel</p>
          <p className="mt-1 break-all font-mono" data-testid="telephony-webhook">
            {webhook}?token=&lt;EXOTEL_WEBHOOK_TOKEN&gt;
          </p>
          <p className="mt-1">
            Exotel does not sign its webhooks, so the secret token is part of the URL. Use HTTPS, and ask Exotel support for their IP addresses to add an allowlist
            {exotel ? ` (${exotel.ip_allowlist ? "allowlist is on" : "allowlist is off"})` : ""}. The token is set on the server and never shown here.
          </p>
        </div>

        <RecentCalls />
      </div>
    </Card>
  );
}

function ConsentBlock({
  consent,
  messagingEnabled,
  canEdit,
  busy,
  run,
}: {
  consent: FollowupConsent;
  messagingEnabled: boolean;
  canEdit: boolean;
  busy: boolean;
  run: (fn: () => Promise<void>, ok: string) => Promise<void>;
}) {
  const [basis, setBasis] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (consent.confirmed) {
    return (
      <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm" data-testid="consent-confirmed">
        <p className="font-medium text-emerald-900">Automatic WhatsApp follow-up is on</p>
        <p className="mt-1 text-emerald-800">Confirmed {formatDateTime(consent.confirmed_at)}: “{consent.basis}”</p>
        {canEdit && (
          <Button variant="secondary" className="mt-2" loading={busy} onClick={() => run(() => apiFetch("/integrations/telephony/consent", { method: "DELETE" }).then(() => undefined), "Automatic follow-up turned off.")}>
            Turn off
          </Button>
        )}
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
      <p className="font-medium text-amber-900">Automatic WhatsApp follow-up is off</p>
      <p className="text-amber-800">
        Missed calls still become leads, but no WhatsApp message is sent to the caller. WhatsApp requires people to have opted in before a business messages them, and simply calling your
        number is not one of the opt-in methods Meta lists. Turn this on only when callers are told about, and agree to, a WhatsApp message (for example an announcement in your call flow or a
        notice where the number is published).{messagingEnabled ? "" : " (WhatsApp sending is also off on this server.)"}
      </p>
      {canEdit && (
        <>
          <Field label="How are callers told and how do they agree?" htmlFor="consent-basis" error={error}>
            <Textarea id="consent-basis" value={basis} maxLength={500} onChange={(e) => setBasis(e.target.value)} placeholder="e.g. The call flow plays: “Press 1 to get a WhatsApp message from CoolAir about your request.”" />
          </Field>
          <label className="flex items-start gap-2 text-amber-900">
            <input type="checkbox" className="mt-1" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />I confirm callers have been told about and agreed to this before we message them.
          </label>
          <Button
            disabled={!agreed}
            loading={busy}
            onClick={() => {
              if (basis.trim().length < 10) return setError("Describe how callers are told and agree (at least 10 characters).");
              setError(null);
              return run(() => apiFetch("/integrations/telephony/consent", { method: "PUT", body: { basis: basis.trim() } }).then(() => undefined), "Automatic follow-up turned on.");
            }}
          >
            Turn on automatic follow-up
          </Button>
        </>
      )}
    </div>
  );
}

function RecentCalls() {
  const { data } = useCalls(8);
  const calls: CallRecord[] = data?.items ?? [];
  return (
    <div>
      <p className="mb-2 text-sm font-medium text-slate-800">Recent calls</p>
      {calls.length === 0 ? (
        <p className="text-sm text-slate-500">No calls received yet.</p>
      ) : (
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200" data-testid="recent-calls">
          {calls.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
              <div>
                <p className="font-medium text-slate-900">{c.from_phone ? formatPhone(c.from_phone) : "Hidden number"}</p>
                <p className="text-xs text-slate-500">
                  {formatDateTime(c.created_at)} · {followupLabel(c.followup_status)}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <span className={cx("rounded-full px-2 py-0.5 text-xs font-medium", c.is_missed ? "bg-rose-50 text-rose-700" : "bg-slate-100 text-slate-600")}>
                  {CALL_STATUS_LABELS[c.status] ?? c.status}
                </span>
                {c.lead_id && (
                  <Link href={`/leads/${c.lead_id}`} className="text-xs font-medium text-indigo-600 hover:underline">
                    Lead
                  </Link>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
