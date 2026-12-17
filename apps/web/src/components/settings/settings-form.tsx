"use client";

import { useState, type FormEvent } from "react";
import { WorkingHoursEditor, normalizeHours } from "@/components/settings/working-hours-editor";
import { AiBadge, LiveDot } from "@/components/ui/data";
import { CheckIcon, SparkleIcon } from "@/components/ui/icons";
import { Button, Card, Field, Input, Notice, Select, Textarea, cx } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { apiFetch, describeError } from "@/lib/api/client";
import type { ServiceItem, Settings, SettingsUpdate, WorkingHours } from "@/lib/api/types";
import { getTimezones } from "@/lib/timezones";
import { blankToNull, MAX_JOB_VALUE_RUPEES, paiseToRupees, rupeesToPaise } from "@/lib/validation";

const MAX_SERVICES = 30;

export type SettingsSection = "hours" | "services" | "ai";

const PERSONALITIES: { label: string; text: string }[] = [
  { label: "Friendly", text: "Warm and friendly. Use the customer's name, keep it light, and be reassuring." },
  { label: "Professional", text: "Polite and professional. Clear, respectful and to the point." },
  { label: "Concise", text: "Very brief. One short question at a time, no small talk." },
];

const SAFEGUARDS = [
  "Never invents prices",
  "Never invents availability",
  "Asks for any missing information",
  "Hands over to you when it is unsure",
  "Confirms an appointment only after your calendar confirms it",
];

export function SettingsForm({
  settings,
  canEdit,
  onSaved,
  active,
  businessName = "your business",
}: {
  settings: Settings;
  canEdit: boolean;
  onSaved: (s: Settings) => void;
  active?: SettingsSection | "none";
  businessName?: string;
}) {
  const toast = useToast();
  const show = (section: SettingsSection) => active === undefined || active === section;
  const [timezone, setTimezone] = useState(settings.timezone);
  const [serviceArea, setServiceArea] = useState(settings.service_area ?? "");
  const [hours, setHours] = useState<WorkingHours>(settings.working_hours);
  const [services, setServices] = useState<ServiceItem[]>(settings.services);
  const [aiEnabled, setAiEnabled] = useState(settings.ai_enabled);
  const [persona, setPersona] = useState(settings.ai_persona ?? "");
  const [duration, setDuration] = useState(String(settings.appointment_duration_minutes));
  const [autoConfirm, setAutoConfirm] = useState(settings.auto_confirm_appointments);
  const [jobValue, setJobValue] = useState(paiseToRupees(settings.average_job_value_paise));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setMessage(null);
    const minutes = Number(duration);
    if (!Number.isInteger(minutes) || minutes < 15 || minutes > 480) {
      return setMessage({ tone: "error", text: "Appointment length must be between 15 and 480 minutes." });
    }
    const jobValuePaise = rupeesToPaise(jobValue);
    if (jobValuePaise === "invalid") {
      return setMessage({ tone: "error", text: `Average job value must be an amount in rupees (up to ${MAX_JOB_VALUE_RUPEES.toLocaleString("en-IN")}), or left blank.` });
    }
    const cleanServices = services
      .map((s) => ({ name: s.name.trim(), description: blankToNull(s.description ?? "") }))
      .filter((s) => s.name !== "");

    const body: SettingsUpdate = {
      timezone,
      service_area: blankToNull(serviceArea),
      working_hours: normalizeHours(hours),
      services: cleanServices,
      ai_enabled: aiEnabled,
      ai_persona: blankToNull(persona),
      appointment_duration_minutes: minutes,
      auto_confirm_appointments: autoConfirm,
      average_job_value_paise: jobValuePaise,
    };
    setBusy(true);
    try {
      onSaved(await apiFetch<Settings>("/settings", { method: "PATCH", body }));
      setMessage({ tone: "success", text: "Settings saved." });
      toast({ title: "Settings saved", description: aiEnabled ? undefined : "The assistant is paused.", tone: "success" });
    } catch (error) {
      setMessage({ tone: "error", text: describeError(error) });
    } finally {
      setBusy(false);
    }
  }

  const updateService = (index: number, patch: Partial<ServiceItem>) =>
    setServices(services.map((s, i) => (i === index ? { ...s, ...patch } : s)));

  return (
    <form onSubmit={onSubmit} className="space-y-5" noValidate>
      {!canEdit && <Notice tone="info">Only owners and admins can change settings.</Notice>}

      <div hidden={!show("hours")}>
      <Card title="Working hours" description="When you take jobs. The assistant uses this when offering appointment times.">
        <div className="mb-4 max-w-xs">
          <Field label="Timezone" htmlFor="timezone">
            <Select id="timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)} disabled={!canEdit}>
              {getTimezones(timezone).map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <WorkingHoursEditor value={hours} onChange={setHours} disabled={!canEdit} />
      </Card>
      </div>

      <div hidden={!show("services")}>
      <Card title="Services" description="What the assistant may offer customers.">
        <div className="space-y-3">
          {services.length === 0 && <p className="text-sm text-slate-500">No services added yet.</p>}
          {services.map((service, index) => (
            <div key={index} className="grid gap-2 sm:grid-cols-[1fr_2fr_auto]">
              <Input
                aria-label={`Service ${index + 1} name`}
                placeholder="e.g. AC repair"
                value={service.name}
                onChange={(e) => updateService(index, { name: e.target.value })}
                maxLength={100}
                disabled={!canEdit}
              />
              <Input
                aria-label={`Service ${index + 1} description`}
                placeholder="Short description (optional)"
                value={service.description ?? ""}
                onChange={(e) => updateService(index, { description: e.target.value })}
                maxLength={500}
                disabled={!canEdit}
              />
              <Button variant="ghost" disabled={!canEdit} aria-label={`Remove service ${index + 1}`} onClick={() => setServices(services.filter((_, i) => i !== index))}>
                Remove
              </Button>
            </div>
          ))}
          {canEdit && services.length < MAX_SERVICES && (
            <Button variant="secondary" onClick={() => setServices([...services, { name: "", description: "" }])}>
              + Add service
            </Button>
          )}
          <Field label="Service area" htmlFor="service-area" hint="Neighbourhoods or cities you cover.">
            <Textarea id="service-area" value={serviceArea} onChange={(e) => setServiceArea(e.target.value)} maxLength={1000} disabled={!canEdit} />
          </Field>
        </div>
      </Card>
      </div>

      <div hidden={!show("ai")} className="space-y-5">
      <Card title="AI assistant & appointments">
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3.5 py-2.5">
            <p className="flex items-center gap-2 text-sm font-medium text-slate-800"><SparkleIcon className="h-4 w-4 text-violet-600" /> AI assistant</p>
            <p className={cx("flex items-center gap-1.5 text-sm font-medium", aiEnabled ? "text-emerald-700" : "text-amber-700")}><LiveDot tone={aiEnabled ? "success" : "warning"} /> {aiEnabled ? "Active" : "Paused"}</p>
          </div>
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" checked={aiEnabled} onChange={(e) => setAiEnabled(e.target.checked)} disabled={!canEdit} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600" />
            <span>
              <span className="font-medium text-slate-900">Let the AI assistant reply to customers</span>
              <span className="block text-slate-500">Turn off to handle every conversation yourself.</span>
            </span>
          </label>
          <div>
            <p className="mb-1.5 text-sm font-medium text-slate-700">Personality</p>
            <div className="flex flex-wrap gap-2" role="group" aria-label="Personality presets">
              {PERSONALITIES.map((p) => (
                <button key={p.label} type="button" disabled={!canEdit} onClick={() => setPersona(p.text)} aria-pressed={persona === p.text}
                  className={cx("rounded-full border px-3 py-1 text-sm transition", persona === p.text ? "border-violet-300 bg-violet-50 text-violet-700" : "border-slate-300 text-slate-600 hover:bg-slate-50", "disabled:opacity-50")}>
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <Field label="Tone & instructions" htmlFor="persona" hint="Optional. Pick a preset above or write your own, e.g. “Friendly, brief, mention our 1-year warranty.” A custom persona needs the Pro plan.">
            <Textarea id="persona" value={persona} onChange={(e) => setPersona(e.target.value)} maxLength={2000} disabled={!canEdit} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Default appointment length (minutes)" htmlFor="duration">
              <Input id="duration" type="number" min={15} max={480} step={15} value={duration} onChange={(e) => setDuration(e.target.value)} disabled={!canEdit} />
            </Field>
            <Field label="Average value of one job (₹)" htmlFor="job-value" hint="Optional. Only used to estimate the revenue on your dashboard. Leave blank to hide it.">
              <Input id="job-value" inputMode="decimal" placeholder="e.g. 1500" value={jobValue} onChange={(e) => setJobValue(e.target.value)} disabled={!canEdit} />
            </Field>
          </div>
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" checked={autoConfirm} onChange={(e) => setAutoConfirm(e.target.checked)} disabled={!canEdit} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600" />
            <span>
              <span className="font-medium text-slate-900">Confirm appointments automatically</span>
              <span className="block text-slate-500">Otherwise you approve each request first.</span>
            </span>
          </label>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Built-in safeguards" description="These are always on. They cannot be turned off.">
          <ul className="space-y-2.5">
            {SAFEGUARDS.map((r) => (
              <li key={r} className="flex items-start gap-2.5 text-sm text-slate-700">
                <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-700"><CheckIcon className="h-3 w-3" /></span>
                {r}
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Preview" description="An example of how the assistant sounds. Illustrative, not a real conversation.">
          <div className="space-y-2.5 text-sm">
            <div className="max-w-[85%] rounded-2xl rounded-bl-md bg-white px-3.5 py-2 text-slate-900 ring-1 ring-line">I need AC repair.</div>
            <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md border border-violet-100 bg-white px-3.5 py-2 text-slate-900 shadow-card">
              <p className="mb-1 flex items-center gap-1"><AiBadge /></p>
              {persona.toLowerCase().includes("brief") || persona === PERSONALITIES[2].text
                ? "Sure. Which area are you in?"
                : `Sure! Sorry we missed your call at ${businessName}. Could you share your location?`}
            </div>
          </div>
        </Card>
      </div>
      </div>

      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {canEdit && active !== "none" && (
        <Button type="submit" loading={busy}>
          Save settings
        </Button>
      )}
    </form>
  );
}
