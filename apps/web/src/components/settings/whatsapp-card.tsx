"use client";

import { useState, type FormEvent } from "react";
import { Button, Card, Field, Input, LoadingBlock, Notice } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { useWhatsAppStatus } from "@/lib/api/hooks";
import type { TemplateConfig, TemplateParam, WhatsAppChannel } from "@/lib/api/types";
import { getEnv } from "@/lib/env";

const PARAMS: Array<{ id: TemplateParam; label: string }> = [
  { id: "business_name", label: "Business name" },
  { id: "customer_name", label: "Customer name" },
  { id: "message_text", label: "Message text" },
];

interface TemplateDraft {
  name: string;
  language: string;
  params: TemplateParam[];
}
const empty: TemplateDraft = { name: "", language: "en", params: [] };
const fromConfig = (c?: TemplateConfig): TemplateDraft => (c ? { name: c.name, language: c.language, params: c.params ?? [] } : empty);
const toConfig = (d: TemplateDraft): TemplateConfig | undefined =>
  d.name.trim() ? { name: d.name.trim(), language: d.language.trim() || "en", params: d.params } : undefined;

function TemplateFields({
  id,
  title,
  hint,
  value,
  onChange,
  disabled,
}: {
  id: string;
  title: string;
  hint: string;
  value: TemplateDraft;
  onChange: (v: TemplateDraft) => void;
  disabled: boolean;
}) {
  return (
    <fieldset className="space-y-2 rounded-lg border border-slate-200 p-3" disabled={disabled}>
      <legend className="px-1 text-sm font-medium text-slate-800">{title}</legend>
      <p className="text-xs text-slate-500">{hint}</p>
      <div className="grid gap-2 sm:grid-cols-[2fr_1fr]">
        <Field label="Approved template name" htmlFor={`${id}-name`}>
          <Input id={`${id}-name`} value={value.name} placeholder="e.g. missed_call_v1" maxLength={512} onChange={(e) => onChange({ ...value, name: e.target.value })} />
        </Field>
        <Field label="Language code" htmlFor={`${id}-lang`}>
          <Input id={`${id}-lang`} value={value.language} placeholder="en" maxLength={10} onChange={(e) => onChange({ ...value, language: e.target.value })} />
        </Field>
      </div>
      <div className="text-xs text-slate-600">
        <p className="mb-1">Fills {"{{1}}, {{2}}…"} in order:</p>
        <div className="flex flex-wrap gap-3">
          {PARAMS.map((p) => (
            <label key={p.id} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={value.params.includes(p.id)}
                onChange={(e) => onChange({ ...value, params: e.target.checked ? [...value.params, p.id] : value.params.filter((x) => x !== p.id) })}
              />
              {p.label}
            </label>
          ))}
        </div>
      </div>
    </fieldset>
  );
}

/** Connects the business's WhatsApp number. Credentials are server environment variables and never appear here. */
export function WhatsAppCard({ canEdit }: { canEdit: boolean }) {
  const { data, error, isLoading, mutate } = useWhatsAppStatus();
  const channel = data?.channel ?? null;
  return isLoading ? (
    <Card title="WhatsApp">
      <LoadingBlock />
    </Card>
  ) : error || !data ? (
    <Card title="WhatsApp">
      <Notice tone="error">{describeError(error)}</Notice>
    </Card>
  ) : (
    <WhatsAppForm
      key={channel?.id ?? "new"}
      channel={channel}
      status={data}
      canEdit={canEdit}
      onChanged={() => mutate()}
    />
  );
}

function WhatsAppForm({
  channel,
  status,
  canEdit,
  onChanged,
}: {
  channel: WhatsAppChannel | null;
  status: { enabled: boolean; credentials_configured: boolean; provider: string; webhook_path: string };
  canEdit: boolean;
  onChanged: () => void;
}) {
  const [phoneNumberId, setPhoneNumberId] = useState(channel?.phone_number_id ?? "");
  const [displayPhone, setDisplayPhone] = useState(channel?.display_phone ?? "");
  const [greeting, setGreeting] = useState(fromConfig(channel?.templates.missed_call_greeting));
  const [reengage, setReengage] = useState(fromConfig(channel?.templates.reengagement));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  let webhookUrl = status.webhook_path;
  try {
    webhookUrl = `${getEnv().apiBaseUrl}${status.webhook_path}`;
  } catch {
    // env not available (tests): show the path only
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setMessage(null);
    if (!/^\d{5,20}$/.test(phoneNumberId.trim())) {
      return setMessage({ tone: "error", text: "The phone number ID is the numeric ID from Meta's API setup page, not the phone number." });
    }
    setBusy(true);
    try {
      await apiFetch("/integrations/whatsapp/channel", {
        method: "PUT",
        body: {
          phone_number_id: phoneNumberId.trim(),
          display_phone: displayPhone.trim() || null,
          templates: { missed_call_greeting: toConfig(greeting), reengagement: toConfig(reengage) },
        },
      });
      setMessage({ tone: "success", text: "WhatsApp number saved." });
      onChanged();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setMessage(null);
    try {
      await apiFetch("/integrations/whatsapp/channel", { method: "DELETE" });
      onChanged();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="WhatsApp" description="Where customers message you and the assistant replies.">
      <form onSubmit={save} className="space-y-4" noValidate>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        {!status.enabled && (
          <Notice tone="info">
            WhatsApp sending is off on this server (messages stay inside the app). Set MESSAGING_PROVIDER=whatsapp_cloud in the API environment to enable it.
          </Notice>
        )}
        {status.enabled && !status.credentials_configured && (
          <Notice tone="error">The server is missing WhatsApp credentials (access token, app secret or verify token).</Notice>
        )}
        {channel && channel.status === "pending" && (
          <Notice tone="info">
            <span data-testid="wa-pending">Waiting for approval.</span> We check that this number belongs to your business before any message is sent from it. Nothing is sent or received on it until it is approved.
          </Notice>
        )}
        {channel && channel.status === "error" && (
          <Notice tone="error">WhatsApp rejected our credentials{channel.last_error ? `: ${channel.last_error}` : ""}. Fix the token on the server; queued messages will then send.</Notice>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Phone number ID" htmlFor="wa-pnid" hint="From Meta: WhatsApp → API setup. Not the phone number itself.">
            <Input id="wa-pnid" inputMode="numeric" value={phoneNumberId} onChange={(e) => setPhoneNumberId(e.target.value)} disabled={!canEdit} />
          </Field>
          <Field label="Display number (optional)" htmlFor="wa-display" hint="e.g. +919876500000">
            <Input id="wa-display" value={displayPhone} onChange={(e) => setDisplayPhone(e.target.value)} disabled={!canEdit} />
          </Field>
        </div>

        <TemplateFields
          id="wa-greeting"
          title="Missed-call greeting template"
          hint="WhatsApp only allows an approved template to start a conversation, so the first message after a missed call uses this. Without it, that message fails and you are told."
          value={greeting}
          onChange={setGreeting}
          disabled={!canEdit}
        />
        <TemplateFields
          id="wa-reengage"
          title="Re-engagement template (optional)"
          hint="Used instead of free text once the customer has not replied for 24 hours."
          value={reengage}
          onChange={setReengage}
          disabled={!canEdit}
        />

        <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <p className="font-medium text-slate-800">Webhook to paste into Meta</p>
          <p className="mt-1 break-all font-mono" data-testid="webhook-url">
            {webhookUrl}
          </p>
          <p className="mt-1">
            Credentials (access token, app secret, verify token) are set in the server environment and never shown here.
            {" "}Status: {status.credentials_configured ? "configured" : "not configured"}.
          </p>
        </div>

        {canEdit ? (
          <div className="flex gap-2">
            <Button type="submit" loading={busy}>
              {channel ? "Save changes" : "Connect number"}
            </Button>
            {channel && (
              <Button variant="secondary" loading={busy} onClick={disconnect}>
                Disconnect
              </Button>
            )}
          </div>
        ) : (
          <p className="text-xs text-slate-500">Only owners and admins can change the WhatsApp connection.</p>
        )}
      </form>
    </Card>
  );
}
