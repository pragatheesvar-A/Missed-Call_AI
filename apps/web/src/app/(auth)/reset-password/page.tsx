"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { OtpInput } from "@/components/auth/otp-input";
import { PasswordInput } from "@/components/auth/password-input";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { useCountdown } from "@/hooks/use-countdown";
import { formatAuthError, formatOtpError } from "@/lib/auth-errors";
import { clearSessionCache } from "@/lib/session-cache";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { isValidEmail, OTP_LENGTH, passwordProblem } from "@/lib/validation";

const RESEND_COOLDOWN_SECONDS = 60;
const CODE_LIFETIME_MS = 10 * 60_000; // supabase/config.toml otp_expiry

function ResetForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { seconds, start } = useCountdown(params.get("sent") ? RESEND_COOLDOWN_SECONDS : 0);
  const [sentAt, setSentAt] = useState<number | null>(() => (params.get("sent") ? Date.now() : null));
  const [email, setEmail] = useState((params.get("email") ?? "").trim());
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!isValidEmail(email)) return setError("Enter the email address the code was sent to.");
    if (code.length !== OTP_LENGTH) return setError(`Enter the ${OTP_LENGTH}-digit code from the email.`);
    const problem = passwordProblem(password);
    if (problem) return setError(problem);
    if (password !== confirm) return setError("The two passwords do not match.");

    setBusy(true);
    const supabase = getSupabaseBrowser();
    const verified = await supabase.auth.verifyOtp({ email: email.trim(), token: code, type: "recovery" });
    if (verified.error) {
      setBusy(false);
      setCode("");
      return setError(formatOtpError(verified.error, sentAt, CODE_LIFETIME_MS));
    }
    const updated = await supabase.auth.updateUser({ password });
    if (updated.error) {
      setBusy(false);
      return setError(formatAuthError(updated.error));
    }
    // A reset means the old password may have been compromised: every other session ends now.
    await supabase.auth.signOut({ scope: "others" });
    clearSessionCache(); // a previous account may have used this tab; never let its data outlive it
    router.replace("/dashboard");
  }

  async function resend() {
    setError(null);
    setInfo(null);
    if (!isValidEmail(email)) return setError("Enter your email address first.");
    const { error: authError } = await getSupabaseBrowser().auth.resetPasswordForEmail(email.trim());
    start(RESEND_COOLDOWN_SECONDS);
    if (authError && authError.status === 429) return setError("Too many requests. Please wait a minute and try again.");
    setSentAt(Date.now());
    setInfo("If there is an account for that email, a new code is on its way. Older codes no longer work.");
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Choose a new password</h1>
        <p className="mt-1 text-sm text-slate-500">Enter the 6-digit code we emailed you and a new password.</p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {info && <Notice tone="success">{info}</Notice>}
      <Field label="Email" htmlFor="email">
        <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      </Field>
      <div>
        <p className="mb-1.5 text-sm font-medium text-slate-700" id="code-label">
          Code from the email
        </p>
        <OtpInput value={code} onChange={setCode} disabled={busy} invalid={!!error && code.length === 0} autoFocus={!!email} label="Six-digit reset code" />
      </div>
      <Field label="New password" htmlFor="password" hint="10+ characters with upper-case, lower-case and numbers.">
        <PasswordInput id="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
      </Field>
      <Field label="Repeat the new password" htmlFor="confirm">
        <PasswordInput id="confirm" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
      </Field>
      <Button type="submit" className="w-full" loading={busy}>
        Set new password
      </Button>
      <div className="flex items-center justify-between text-sm">
        <button type="button" onClick={resend} disabled={seconds > 0} className="font-medium text-indigo-600 hover:underline disabled:cursor-not-allowed disabled:text-slate-400 disabled:no-underline">
          {seconds > 0 ? `Resend code in ${seconds}s` : "Send a new code"}
        </button>
        <Link href="/login" className="text-slate-500 hover:text-slate-700 hover:underline">
          Back to sign in
        </Link>
      </div>
    </form>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetForm />
    </Suspense>
  );
}
