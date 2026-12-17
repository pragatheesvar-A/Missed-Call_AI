"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { PasswordInput } from "@/components/auth/password-input";
import { SignupSteps } from "@/components/auth/signup-steps";
import { CheckIcon } from "@/components/ui/icons";
import { Button, Field, Input, LoadingBlock, Notice, Select, cx } from "@/components/ui/primitives";
import type { Industry } from "@/lib/api/types";
import { formatAuthError, isAlreadyRegistered, isRateLimited } from "@/lib/auth-errors";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { isValidE164, isValidEmail, MIN_PASSWORD_LENGTH, passwordProblem } from "@/lib/validation";

const BUSINESS_TYPES: { value: Industry; label: string }[] = [
  { value: "ac_service", label: "AC Service" },
  { value: "plumbing", label: "Plumber" },
  { value: "electrical", label: "Electrician" },
  { value: "appliance_repair", label: "Appliance Repair" },
  { value: "other", label: "Other" },
];

// Everything except the password survives "Change email" and a page reload, in this tab only.
const DRAFT_KEY = "mc.signup.draft";
interface Draft {
  businessName: string;
  industry: Industry;
  phone: string;
  serviceArea: string;
  ownerName: string;
  email: string;
}
const EMPTY: Draft = { businessName: "", industry: "ac_service", phone: "", serviceArea: "", ownerName: "", email: "" };

function loadDraft(): Draft {
  try {
    const raw = sessionStorage.getItem(DRAFT_KEY);
    return raw ? { ...EMPTY, ...(JSON.parse(raw) as Partial<Draft>) } : EMPTY;
  } catch {
    return EMPTY;
  }
}

const RULES = [
  { label: `${MIN_PASSWORD_LENGTH}+ characters`, ok: (p: string) => p.length >= MIN_PASSWORD_LENGTH },
  { label: "Upper-case letter", ok: (p: string) => /[A-Z]/.test(p) },
  { label: "Lower-case letter", ok: (p: string) => /[a-z]/.test(p) },
  { label: "Number", ok: (p: string) => /\d/.test(p) },
];

const subscribeNever = () => () => {};

export default function SignupPage() {
  // The saved draft lives in sessionStorage, which only exists in the browser: render the form there.
  const inBrowser = useSyncExternalStore(subscribeNever, () => true, () => false);
  return inBrowser ? <SignupForm /> : <LoadingBlock rows={4} label="Loading…" />;
}

function SignupForm() {
  const router = useRouter();
  const [step, setStep] = useState<0 | 1>(0);
  const [draft, setDraft] = useState<Draft>(loadDraft);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [registered, setRegistered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const cooldownRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => { if (cooldownRef.current) clearInterval(cooldownRef.current); }, []);

  function startCooldown(seconds = 60) {
    setCooldown(seconds);
    cooldownRef.current = setInterval(() => {
      setCooldown((s) => {
        if (s <= 1) { clearInterval(cooldownRef.current!); return 0; }
        return s - 1;
      });
    }, 1000);
  }

  const update = (patch: Partial<Draft>) => {
    setDraft((d) => {
      const next = { ...d, ...patch };
      try {
        sessionStorage.setItem(DRAFT_KEY, JSON.stringify(next));
      } catch {
        // Private mode or blocked storage: the form still works, it just is not remembered.
      }
      return next;
    });
  };

  function toAccount(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!draft.businessName.trim()) return setError("Enter your business name.");
    if (draft.phone.trim() && !isValidE164(draft.phone.trim())) return setError("Phone number must be in international format, e.g. +919876543210.");
    setStep(1);
  }

  async function createAccount(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setRegistered(false);
    if (!draft.ownerName.trim()) return setError("Enter your name.");
    if (!isValidEmail(draft.email)) return setError("Enter a valid email address.");
    const problem = passwordProblem(password);
    if (problem) return setError(problem);
    if (password !== confirm) return setError("The two passwords do not match.");

    setBusy(true);
    const email = draft.email.trim();
    const signUpPromise = getSupabaseBrowser().auth.signUp({
      email,
      password,
      options: {
        data: {
          full_name: draft.ownerName.trim(),
          business_name: draft.businessName.trim(),
          industry: draft.industry,
          business_phone: draft.phone.trim() || null,
          service_area: draft.serviceArea.trim() || null,
        },
      },
    });
    const timeoutPromise = new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error("Failed to fetch")), 8000)
    );
    let signUpResult: Awaited<typeof signUpPromise> | null = null;
    try {
      signUpResult = await Promise.race([signUpPromise, timeoutPromise]);
    } catch {
      setBusy(false);
      return setError(formatAuthError({ message: "Failed to fetch" }));
    }
    setBusy(false);
    const { data, error: authError } = signUpResult;
    if (authError) {
      setRegistered(isAlreadyRegistered(authError));
      if (isRateLimited(authError)) startCooldown(60);
      return setError(formatAuthError(authError));
    }
    if (data.session) {
      router.replace("/onboarding");
    } else {
      router.push(`/verify?email=${encodeURIComponent(email)}&sent=${Date.now()}`);
    }
  }

  return (
    <div>
      <SignupSteps current={step} />
      {step === 0 ? (
        <form onSubmit={toAccount} className="space-y-4" noValidate key="business">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">Create your AI receptionist</h1>
            <p className="mt-1 text-sm text-slate-500">First, tell us about your business. It takes a minute.</p>
          </div>
          {error && <Notice tone="error">{error}</Notice>}
          <Field label="Business name" htmlFor="business-name">
            <Input id="business-name" autoComplete="organization" value={draft.businessName} onChange={(e) => update({ businessName: e.target.value })} maxLength={200} required autoFocus />
          </Field>
          <Field label="Business type" htmlFor="business-type">
            <Select id="business-type" value={draft.industry} onChange={(e) => update({ industry: e.target.value as Industry })}>
              {BUSINESS_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </Select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Phone number (optional)" htmlFor="business-phone" hint="International format. New-lead alerts go here.">
              <Input id="business-phone" type="tel" autoComplete="tel" placeholder="+919876543210" value={draft.phone} onChange={(e) => update({ phone: e.target.value })} />
            </Field>
            <Field label="Service area (optional)" htmlFor="service-area" hint="Cities or neighbourhoods you cover.">
              <Input id="service-area" placeholder="e.g. Coimbatore" value={draft.serviceArea} onChange={(e) => update({ serviceArea: e.target.value })} maxLength={500} />
            </Field>
          </div>
          <Button type="submit" className="w-full">Continue</Button>
          <p className="text-center text-sm text-slate-500">
            Already have an account?{" "}
            <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in</Link>
          </p>
        </form>
      ) : (
        <form onSubmit={createAccount} className="space-y-4" noValidate key="account">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">Your account</h1>
            <p className="mt-1 text-sm text-slate-500">
              For <span className="font-medium text-slate-700">{draft.businessName.trim()}</span>. We will email you a code to verify it.
            </p>
          </div>
          {error && (
            <Notice tone="error">
              {error}
              {registered && (
                <>
                  {" "}
                  <Link href="/login" className="font-semibold underline">Sign in</Link> ·{" "}
                  <Link href="/forgot-password" className="font-semibold underline">Reset password</Link>
                </>
              )}
            </Notice>
          )}
          <Field label="Owner name" htmlFor="owner-name">
            <Input id="owner-name" autoComplete="name" value={draft.ownerName} onChange={(e) => update({ ownerName: e.target.value })} maxLength={200} required autoFocus />
          </Field>
          <Field label="Email" htmlFor="email">
            <Input id="email" type="email" autoComplete="email" value={draft.email} onChange={(e) => update({ email: e.target.value })} required />
          </Field>
          <Field label="Password" htmlFor="password">
            <PasswordInput id="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required aria-describedby="password-rules" />
          </Field>
          <ul id="password-rules" className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs" aria-label="Password rules">
            {RULES.map((r) => {
              const ok = r.ok(password);
              return (
                <li key={r.label} className={cx("flex items-center gap-1.5 transition-colors", ok ? "text-emerald-700" : "text-slate-500")}>
                  <span className={cx("flex h-3.5 w-3.5 items-center justify-center rounded-full", ok ? "bg-emerald-100" : "bg-slate-100")}>
                    {ok && <CheckIcon className="h-2.5 w-2.5" />}
                  </span>
                  {r.label}
                  <span className="sr-only">{ok ? " (met)" : " (not met yet)"}</span>
                </li>
              );
            })}
          </ul>
          <Field label="Confirm password" htmlFor="confirm-password" error={confirm && confirm !== password ? "The passwords do not match yet." : null}>
            <PasswordInput id="confirm-password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          </Field>
          <Button type="submit" className="w-full" loading={busy} disabled={busy || cooldown > 0}>
            {cooldown > 0 ? `Try again in ${cooldown}s` : "Create My AI Receptionist"}
          </Button>
          <div className="flex items-center justify-between text-sm">
            <button type="button" onClick={() => { setError(null); setStep(0); }} className="font-medium text-slate-500 hover:text-slate-800">
              ← Back
            </button>
            <span className="text-slate-500">
              Already have an account? <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in</Link>
            </span>
          </div>
          <p className="text-center text-xs text-slate-500">
            By creating an account you agree to the <Link href="/terms" className="underline">Terms</Link> and the{" "}
            <Link href="/privacy" className="underline">Privacy notice</Link>.
          </p>
        </form>
      )}
    </div>
  );
}
