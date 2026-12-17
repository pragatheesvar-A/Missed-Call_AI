"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { useSWRConfig } from "swr";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { WorkingHoursEditor, normalizeHours } from "@/components/settings/working-hours-editor";
import { Pill } from "@/components/ui/data";
import { CalendarIcon, CheckIcon, PhoneMissedIcon, SparkleIcon, UsersIcon } from "@/components/ui/icons";
import { Button, Field, Input, LoadingBlock, Notice, Select, cx, linkButton } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { useCalendarStatus, useMe, useSettings, useTelephony, useWhatsAppStatus } from "@/lib/api/hooks";
import type { Business, BusinessCreate, ConnectUrl, Industry, Settings, WorkingHours } from "@/lib/api/types";
import { INDUSTRY_LABELS } from "@/lib/format";
import { browserTimezone, getTimezones } from "@/lib/timezones";
import { blankToNull, isValidE164 } from "@/lib/validation";

const STEPS = ["Business", "Services", "Hours", "AI assistant", "Connect", "Ready"] as const;
const INDUSTRIES = Object.keys(INDUSTRY_LABELS) as Industry[];
const text = (v: unknown) => (typeof v === "string" ? v : "");

const PRESETS: Record<Industry, string[]> = {
  ac_service: ["AC repair", "AC installation", "AC gas refill", "AC servicing"],
  plumbing: ["Leak repair", "Pipe fitting", "Drain cleaning", "Tap & fixture repair"],
  electrical: ["Wiring", "Fan & light repair", "Switchboard repair", "Inverter & UPS"],
  appliance_repair: ["Washing machine repair", "Refrigerator repair", "Microwave repair", "Water purifier service"],
  other: [],
};

export default function OnboardingPage() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const { data: me, isLoading } = useMe();
  const settings = useSettings();
  // When Google redirects back here after a mid-onboarding calendar connect, initialize directly at
  // step 4 and mark started so the effect below never tries to redirect away to the dashboard.
  const [step, setStep] = useState(() =>
    typeof window !== "undefined" && new URLSearchParams(window.location.search).has("calendar") ? 4 : 0,
  );
  const [started, setStarted] = useState(() =>
    typeof window !== "undefined" && new URLSearchParams(window.location.search).has("calendar"),
  );

  const [name, setName] = useState("");
  const [industry, setIndustry] = useState<Industry>("ac_service");
  const [phone, setPhone] = useState("");
  const [timezone, setTimezone] = useState(browserTimezone);
  const [services, setServices] = useState<string[]>([]);
  const [custom, setCustom] = useState("");
  const [serviceArea, setServiceArea] = useState("");
  const [hours, setHours] = useState<WorkingHours | null>(null);
  const [aiOn, setAiOn] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (me && me.memberships.length > 0 && !started) {
      router.replace("/dashboard");
    }
  }, [me, router, started]);

  // What the owner typed at sign-up (stored with the account) pre-fills this form, so nothing is asked twice.
  // It only pre-fills: the API validates and creates the business as before.
  useEffect(() => {
    let cancelled = false;
    getSupabaseBrowser()
      .auth.getUser()
      .then(({ data }) => {
        const meta = data.user?.user_metadata ?? {};
        if (cancelled) return;
        setName((v) => v || text(meta.business_name));
        setIndustry((v) => (INDUSTRIES.includes(meta.industry as Industry) ? (meta.industry as Industry) : v));
        setPhone((v) => v || text(meta.business_phone));
        setServiceArea((v) => v || text(meta.service_area));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);
  const hoursValue = hours ?? settings.data?.working_hours ?? null;

  async function createBusiness(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!name.trim()) return setError("Enter your business name.");
    if (phone.trim() && !isValidE164(phone)) return setError("Phone must be in international format, e.g. +919876543210.");
    setBusy(true);
    try {
      const body: BusinessCreate = { name: name.trim(), industry, owner_phone: blankToNull(phone), timezone };
      setStarted(true);
      await apiFetch<Business>("/businesses", { method: "POST", body });
      await mutate((key) => Array.isArray(key));
      setServices(PRESETS[industry].slice(0, 2));
      setStep(1);
    } catch (err) {
      setStarted(false);
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  async function save(patch: Partial<Settings>, next: number) {
    setError(null);
    setBusy(true);
    try {
      await apiFetch<Settings>("/settings", { method: "PATCH", body: patch });
      await settings.mutate();
      setStep(next);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  if (isLoading || (me && me.memberships.length > 0 && !started)) return <LoadingBlock />;

  const toggle = (s: string) => setServices((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  const addCustom = () => {
    const v = custom.trim();
    if (v && !services.includes(v) && services.length < 30) setServices([...services, v]);
    setCustom("");
  };

  return (
    <main className="min-h-dvh bg-background">
      <header className="flex h-16 items-center justify-between px-4 sm:px-8">
        <div className="flex items-center gap-2.5"><LogoMark /><Wordmark /></div>
        <p className="text-sm text-slate-500">Setup takes about two minutes</p>
      </header>

      <div className="mx-auto w-full max-w-xl px-4 pb-16 pt-4 sm:pt-8">
        <ol className="mb-8 hidden items-center justify-between sm:flex" aria-label="Setup progress">
          {STEPS.map((label, i) => (
            <li key={label} className="flex flex-1 items-center last:flex-none">
              <span className="flex items-center gap-2">
                <span
                  aria-current={i === step ? "step" : undefined}
                  className={cx(
                    "flex h-7 w-7 items-center justify-center rounded-full text-xs font-semibold transition-colors duration-300",
                    i < step ? "bg-emerald-500 text-white" : i === step ? "bg-indigo-600 text-white ring-4 ring-indigo-100" : "bg-slate-200 text-slate-500",
                  )}
                >
                  {i < step ? <CheckIcon className="h-3.5 w-3.5" /> : i + 1}
                </span>
                <span className={cx("whitespace-nowrap text-sm", i === step ? "font-medium text-slate-900" : "text-slate-500")}>{label}</span>
              </span>
              {i < STEPS.length - 1 && <span className={cx("mx-2 h-px min-w-3 flex-1 transition-colors duration-300", i < step ? "bg-emerald-400" : "bg-slate-200")} />}
            </li>
          ))}
        </ol>
        <div className="mb-6 sm:hidden">
          <p className="mb-2 text-sm font-medium text-slate-700">Step {step + 1} of {STEPS.length}: {STEPS[step]}</p>
          <div className="h-1.5 rounded-full bg-slate-200" role="progressbar" aria-valuenow={step + 1} aria-valuemin={1} aria-valuemax={STEPS.length} aria-label="Setup progress">
            <div className="h-1.5 rounded-full bg-indigo-600 transition-[width] duration-300" style={{ width: `${((step + 1) / STEPS.length) * 100}%` }} />
          </div>
        </div>

        <div key={step} className="animate-fade-up rounded-2xl border border-line bg-white p-6 shadow-card sm:p-8">
          {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}

          {step === 0 && (
            <form onSubmit={createBusiness} noValidate className="space-y-4">
              <div>
                <h1 className="text-xl font-semibold tracking-tight text-slate-900">Set up your AI receptionist</h1>
                <p className="mt-1 text-sm text-slate-500">Answers your missed calls on WhatsApp. Takes about 2 minutes to set up.</p>
              </div>
              <Field label="Business name" htmlFor="name" hint="This appears in AI messages to customers.">
                <Input id="name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required autoFocus placeholder="e.g. Rajan AC Services" />
              </Field>
              <Field label="What do you do?" htmlFor="industry" hint="The AI will only offer services that match your trade.">
                <Select id="industry" value={industry} onChange={(e) => setIndustry(e.target.value as Industry)}>
                  {Object.entries(INDUSTRY_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </Select>
              </Field>
              <Field label="Your mobile number" htmlFor="phone" hint="Get a notification when a new lead comes in. Optional.">
                <Input id="phone" type="tel" placeholder="+919876543210" value={phone} onChange={(e) => setPhone(e.target.value)} />
              </Field>
              <Field label="Timezone" htmlFor="timezone" hint="Used when the AI offers appointment times to customers.">
                <Select id="timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                  {getTimezones(timezone).map((tz) => <option key={tz} value={tz}>{tz}</option>)}
                </Select>
              </Field>
              <Button type="submit" className="w-full" loading={busy}>Continue →</Button>
            </form>
          )}

          {step === 1 && (
            <div className="space-y-4">
              <div>
                <h1 className="text-xl font-semibold tracking-tight text-slate-900">What services do you offer?</h1>
                <p className="mt-1 text-sm text-slate-500">The assistant only offers what you list here.</p>
              </div>
              <div className="flex flex-wrap gap-2" role="group" aria-label="Common services">
                {[...new Set([...PRESETS[industry], ...services])].map((s) => (
                  <button key={s} type="button" aria-pressed={services.includes(s)} onClick={() => toggle(s)}
                    className={cx("rounded-full border px-3.5 py-1.5 text-sm transition", services.includes(s) ? "border-indigo-300 bg-indigo-50 font-medium text-indigo-700" : "border-slate-300 text-slate-600 hover:bg-slate-50")}>
                    {services.includes(s) && <CheckIcon className="mr-1 inline h-3.5 w-3.5" />}{s}
                  </button>
                ))}
              </div>
              <div className="flex gap-2">
                <Input aria-label="Add another service" placeholder="Add another service" value={custom} maxLength={100} onChange={(e) => setCustom(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addCustom(); } }} />
                <Button variant="secondary" onClick={addCustom} disabled={!custom.trim()}>Add</Button>
              </div>
              <Field label="Service area" htmlFor="service-area" hint="Cities or neighbourhoods you cover. The assistant tells customers outside it.">
                <Input id="service-area" placeholder="e.g. Coimbatore" value={serviceArea} maxLength={500} onChange={(e) => setServiceArea(e.target.value)} />
              </Field>
              <Actions
                busy={busy}
                onBack={() => setStep(0)}
                onSkip={() => setStep(2)}
                onNext={() => save({ services: services.map((s) => ({ name: s, description: null })), service_area: serviceArea.trim() || null }, 2)}
              />
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <div>
                <h1 className="text-xl font-semibold tracking-tight text-slate-900">When do you take jobs?</h1>
                <p className="mt-1 text-sm text-slate-500">Used when the assistant offers appointment times.</p>
              </div>
              {hoursValue ? <WorkingHoursEditor value={hoursValue} onChange={setHours} /> : <LoadingBlock rows={3} />}
              <Actions busy={busy} onBack={() => setStep(1)} onSkip={() => setStep(3)} onNext={() => save({ working_hours: normalizeHours(hoursValue ?? {}) }, 3)} />
            </div>
          )}

          {step === 3 && (
            <div className="space-y-4">
              <div>
                <h1 className="text-xl font-semibold tracking-tight text-slate-900">Your AI receptionist</h1>
                <p className="mt-1 text-sm text-slate-500">When a call is missed, it messages the customer, asks what they need and offers a time.</p>
              </div>
              <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl border border-line p-4 transition hover:bg-slate-50">
                <span>
                  <span className="block text-sm font-medium text-slate-900">Let the assistant reply to customers</span>
                  <span className="mt-0.5 block text-sm text-slate-500">You can take over any conversation with one click, and switch this off any time in Settings.</span>
                </span>
                <input type="checkbox" className="mt-1 h-5 w-5 accent-indigo-600" checked={aiOn} onChange={(e) => setAiOn(e.target.checked)} />
              </label>
              <ul className="space-y-2 rounded-xl bg-violet-50/60 p-4 text-sm text-slate-700" aria-label="What the assistant will never do">
                {["Never invents prices or availability", "Never claims a booking your calendar has not confirmed", "Hands over to you when it is unsure"].map((t) => (
                  <li key={t} className="flex items-start gap-2"><CheckIcon className="mt-0.5 h-4 w-4 shrink-0 text-violet-600" />{t}</li>
                ))}
              </ul>
              <Actions busy={busy} onBack={() => setStep(2)} onSkip={() => setStep(4)} onNext={() => save({ ai_enabled: aiOn }, 4)} />
            </div>
          )}
          {step === 4 && <ConnectStep onBack={() => setStep(3)} onNext={() => setStep(5)} />}

          {step === 5 && (
            <div className="py-2 text-center">
              <div className="mx-auto mb-6 flex max-w-sm items-center justify-between" aria-hidden="true">
                {[
                  { icon: <PhoneMissedIcon className="h-5 w-5" />, label: "Call" },
                  { icon: <SparkleIcon className="h-5 w-5" />, label: "AI", ai: true },
                  { icon: <UsersIcon className="h-5 w-5" />, label: "Lead" },
                  { icon: <CalendarIcon className="h-5 w-5" />, label: "Booking" },
                ].map((n, i) => (
                  <div key={n.label} className="flex items-center gap-2 animate-pop-in" style={{ animationDelay: `${i * 180}ms` }}>
                    <span className="flex flex-col items-center gap-1.5">
                      <span className={cx("flex h-11 w-11 items-center justify-center rounded-xl text-white shadow-sm ring-1 ring-white/20", n.ai ? "bg-violet-600 shadow-[0_0_12px_rgba(124,58,237,0.35)]" : "bg-indigo-600")}>{n.icon}</span>
                      <span className="text-xs font-medium text-slate-600">{n.label}</span>
                    </span>
                    {i < 3 && <span className="mb-5 font-semibold text-slate-300">→</span>}
                  </div>
                ))}
              </div>
              <h1 className="text-xl font-semibold tracking-tight text-slate-900">You&apos;re ready to recover missed calls.</h1>
              <p className="mx-auto mt-2 max-w-sm text-sm text-slate-500">The next time a customer calls and nobody answers, MissedCall AI takes it from there.</p>

              {/* Live Preview of Assistant Message */}
              <div className="mx-auto mt-5 max-w-md rounded-xl border border-violet-200/90 bg-violet-50/50 p-4 text-left shadow-sm">
                <div className="flex items-center gap-2 mb-2">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-violet-600 text-white">
                    <SparkleIcon className="h-3 w-3" />
                  </span>
                  <span className="text-xs font-semibold text-violet-800">Your AI will send this message</span>
                  <span className="ml-auto text-[11px] text-slate-400">WhatsApp</span>
                </div>
                <p className="text-xs leading-relaxed text-slate-700 bg-white p-3 rounded-lg border border-violet-100 shadow-card">
                  &ldquo;Hi! Thanks for calling {name || "our business"}. We&apos;re currently on a job and missed your call. How can we help you today with your {services[0] || "service"}?&rdquo;
                </p>
              </div>

              {/* Test your AI callout */}
              <div className="mx-auto mt-4 max-w-md rounded-xl border border-indigo-200/80 bg-indigo-50/50 p-4 text-left">
                <p className="text-sm font-medium text-indigo-900 mb-1">Want to test it right now?</p>
                <p className="text-xs text-indigo-700">
                  Go to your dashboard and use the <strong>&ldquo;Simulate a missed call&rdquo;</strong> button. You&apos;ll see exactly what happens — a lead will be created and the AI will be ready to chat.
                </p>
              </div>

              <Button className="mt-6 w-full" onClick={() => router.replace("/dashboard")}>Go to Dashboard</Button>
              <p className="mt-2 text-xs text-slate-400">You can always change any of this in Settings.</p>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

function Actions({ busy, onBack, onSkip, onNext }: { busy: boolean; onBack: () => void; onSkip: () => void; onNext: () => void }) {
  return (
    <div className="flex items-center justify-between gap-3 pt-2">
      <Button variant="ghost" onClick={onBack}>Back</Button>
      <div className="flex items-center gap-2">
        <Button variant="ghost" onClick={onSkip}>Skip for now</Button>
        <Button onClick={onNext} loading={busy}>Continue</Button>
      </div>
    </div>
  );
}

function calendarReturnFlag(): "connected" | "error" | null {
  if (typeof window === "undefined") return null;
  const value = new URLSearchParams(window.location.search).get("calendar");
  return value === "connected" || value === "error" ? value : null;
}

/** Phone and WhatsApp need provider accounts, so those stay a status-only "connect from Settings" note.
 * Google Calendar is connected directly here with one click - Google's own OAuth consent screen is the
 * only step in between, since a calendar connection can never be granted without the owner authorizing
 * it themselves. */
function ConnectStep({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const wa = useWhatsAppStatus();
  const tel = useTelephony();
  const cal = useCalendarStatus();
  const [busy, setBusy] = useState(false);
  const [calMessage] = useState(() => {
    const flag = calendarReturnFlag();
    if (flag === "connected") return { tone: "success" as const, text: "Google Calendar connected." };
    if (flag === "error") return { tone: "error" as const, text: "Google Calendar could not be connected. Please try again." };
    return null;
  });
  const waOn = wa.data?.channel?.status === "active" || (wa.data?.provider === "simulated" && !!wa.data?.enabled);
  const numberOn = (tel.data?.numbers.length ?? 0) > 0;
  const calOn = !!cal.data?.connected;
  const ok = waOn && numberOn && calOn;

  async function connectGoogleCalendar() {
    setBusy(true);
    try {
      const { url } = await apiFetch<ConnectUrl>("/integrations/google/connect?return_to=onboarding", { method: "POST" });
      window.location.assign(url);
    } catch {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Connect your tools</h1>
        <p className="mt-1 text-sm text-slate-500">
          Connect your calendar now so the AI can book real appointments. Phone and WhatsApp each need their own provider account - skip those for now and connect them from Settings whenever you are ready.
        </p>
      </div>
      {calMessage && <Notice tone={calMessage.tone}>{calMessage.text}</Notice>}
      <ul className="space-y-2.5">
        <li className="flex items-center justify-between gap-3 rounded-xl border border-line px-4 py-3">
          <span className="text-sm font-medium text-slate-800">Google Calendar</span>
          {calOn ? (
            <Pill tone="success">Connected</Pill>
          ) : cal.data?.google_configured ? (
            <Button loading={busy} onClick={connectGoogleCalendar}>Connect</Button>
          ) : (
            <Pill tone="warning">Not set up on server</Pill>
          )}
        </li>
        <li className="flex items-center justify-between rounded-xl border border-line px-4 py-3">
          <span className="text-sm font-medium text-slate-800">Business phone number</span>
          <Pill tone={numberOn ? "success" : "warning"}>{numberOn ? "Connected" : "Not connected yet"}</Pill>
        </li>
        <li className="flex items-center justify-between rounded-xl border border-line px-4 py-3">
          <span className="text-sm font-medium text-slate-800">WhatsApp</span>
          <Pill tone={waOn ? "success" : "warning"}>{waOn ? "Connected" : "Not connected yet"}</Pill>
        </li>
      </ul>
      {(!numberOn || !waOn) && <Link href="/settings" target="_blank" className={linkButton("secondary", "w-full")}>Open Settings to connect phone &amp; WhatsApp</Link>}
      <div className="flex items-center justify-between gap-3 pt-2">
        <Button variant="ghost" onClick={onBack}>Back</Button>
        <Button onClick={onNext}>{ok ? "Continue" : "Skip for now"}</Button>
      </div>
    </div>
  );
}
