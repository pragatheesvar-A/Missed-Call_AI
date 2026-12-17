"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { OtpInput } from "@/components/auth/otp-input";
import { SignupSteps } from "@/components/auth/signup-steps";
import { CheckIcon } from "@/components/ui/icons";
import { Button, Notice } from "@/components/ui/primitives";
import { useCountdown } from "@/hooks/use-countdown";
import { formatAuthError, formatOtpError, isNetworkFailure, isRateLimited, maskEmail } from "@/lib/auth-errors";
import { clearSessionCache } from "@/lib/session-cache";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { OTP_LENGTH } from "@/lib/validation";

const RESEND_COOLDOWN_SECONDS = 60; // the auth server enforces the same minimum gap between emails
const CODE_LIFETIME_MS = 10 * 60_000; // supabase/config.toml otp_expiry
const MAX_WRONG_CODES = 5; // then a new code is required (the server limits verification attempts too)
// Local development only: where the local auth server's emails can be read (they never reach a real inbox).
const DEV_INBOX_URL = process.env.NEXT_PUBLIC_DEV_INBOX_URL;

const nowMs = () => Date.now();
const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

/** `sent` is the time the code was emailed (ms); older links carry "1", meaning "just now". */
function sentTime(param: string | null): number | null {
  if (!param) return null;
  const n = Number(param);
  return Number.isFinite(n) && n > 1_000_000_000_000 ? n : Date.now();
}

function VerifyForm() {
  const router = useRouter();
  const params = useSearchParams();
  const email = (params.get("email") ?? "").trim();
  // Customers who signed up to find a service provider are not setting up a business.
  const isCustomer = params.get("flow") === "customer";
  const [sentAt, setSentAt] = useState<number | null>(() => sentTime(params.get("sent")));
  // A fixed start (not derived from the clock) so the server and browser render the same first frame.
  const { seconds, start } = useCountdown(params.get("sent") ? RESEND_COOLDOWN_SECONDS : 0);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [wrong, setWrong] = useState(0);
  const [busy, setBusy] = useState(false);
  const [resending, setResending] = useState(false);
  const [done, setDone] = useState(false);

  if (!email) {
    return (
      <div className="space-y-3">
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Verify your email</h1>
        <Notice tone="info">Start from the sign-up page so we know which email to verify.</Notice>
        <Link href={isCustomer ? "/services/signup" : "/signup"} className="block text-center text-sm font-medium text-indigo-600 hover:underline">
          Create an account
        </Link>
      </div>
    );
  }

  async function verify(token: string) {
    if (busy || wrong >= MAX_WRONG_CODES) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    let authError: { status?: number; message?: string; code?: string } | null = null;
    try {
      ({ error: authError } = await getSupabaseBrowser().auth.verifyOtp({ email, token, type: "signup" }));
    } catch {
      authError = { message: "Failed to fetch" };
    }
    if (authError) {
      const counted = !isNetworkFailure(authError) && !isRateLimited(authError);
      const next = counted ? wrong + 1 : wrong;
      setWrong(next);
      setCode("");
      setBusy(false);
      setError(next >= MAX_WRONG_CODES ? "Too many attempts. Request a new code to try again." : formatOtpError(authError, sentAt, CODE_LIFETIME_MS));
      return;
    }
    setDone(true);
    clearSessionCache(); // a previous account may have used this tab; never let its data outlive it
    // Short delay to show the success state. router.replace is safe here — the component stays
    // mounted for the 900ms while the success UI is visible; users cannot navigate away in that window.
    const t = setTimeout(() => router.replace(isCustomer ? "/services/welcome" : "/onboarding"), 900);
    return () => clearTimeout(t);
  }

  async function resend() {
    setResending(true);
    setError(null);
    setInfo(null);
    let authError: { status?: number; message?: string; code?: string } | null = null;
    try {
      ({ error: authError } = await getSupabaseBrowser().auth.resend({ type: "signup", email }));
    } catch {
      authError = { message: "Failed to fetch" };
    }
    setResending(false);
    if (authError) {
      // The server refuses a second email inside its cooldown: show the wait rather than a raw error.
      if (isRateLimited(authError) || /seconds/i.test(authError.message ?? "")) start(RESEND_COOLDOWN_SECONDS);
      return setError(formatAuthError(authError));
    }
    setWrong(0);
    setCode("");
    setSentAt(nowMs());
    start(RESEND_COOLDOWN_SECONDS);
    setInfo("Verification code sent. Older codes no longer work.");
  }

  if (done) {
    return (
      <div>
        {!isCustomer && <SignupSteps current={2} />}
        <div className="space-y-3 py-4 text-center" role="status" data-testid="verified">
          <span className="mx-auto flex h-14 w-14 animate-pop-in items-center justify-center rounded-full bg-emerald-100 text-emerald-600">
            <CheckIcon className="h-7 w-7" />
          </span>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">Email verified</h1>
          <p className="text-sm text-slate-500">Taking you to set up your AI receptionist…</p>
        </div>
      </div>
    );
  }

  const locked = wrong >= MAX_WRONG_CODES;
  return (
    <div>
      {!isCustomer && <SignupSteps current={2} />}
      <div className="space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">Check your email</h1>
          <p className="mt-1 text-sm text-slate-500">
            We sent a verification code to <strong className="text-slate-800" data-testid="masked-email">{maskEmail(email)}</strong>.
            Enter the {OTP_LENGTH} digits below. The code expires in 10 minutes.
          </p>
        </div>
        {error && <Notice tone="error">{error}</Notice>}
        {info && <Notice tone="success">{info}</Notice>}
        <OtpInput value={code} onChange={setCode} onComplete={verify} disabled={busy || locked} invalid={!!error} />
        <Button className="w-full" loading={busy} disabled={code.length !== OTP_LENGTH || locked} onClick={() => verify(code)}>
          {busy ? "Verifying…" : "Verify"}
        </Button>
        <div className="flex items-center justify-between text-sm">
          <button
            type="button"
            onClick={resend}
            disabled={seconds > 0 || resending}
            className="font-medium text-indigo-600 hover:underline disabled:cursor-not-allowed disabled:text-slate-400 disabled:no-underline"
          >
            {resending ? "Sending…" : seconds > 0 ? <span className="tnum">Resend available in {clock(seconds)}</span> : "Resend code"}
          </button>
          <Link href={isCustomer ? "/services/signup" : "/signup"} className="text-slate-500 hover:text-slate-800 hover:underline">
            Change email
          </Link>
        </div>
        <p className="text-xs text-slate-500">No email? Check your spam or promotions folder, then resend.</p>
        {DEV_INBOX_URL && (
          <Notice tone="info">
            <span data-testid="dev-inbox">
              Local development: codes are not sent to real inboxes. Read them in the{" "}
              <a href={DEV_INBOX_URL} target="_blank" rel="noopener noreferrer" className="font-semibold underline">test inbox</a>.
            </span>
          </Notice>
        )}
      </div>
    </div>
  );
}

export default function VerifyPage() {
  return (
    <Suspense fallback={null}>
      <VerifyForm />
    </Suspense>
  );
}
