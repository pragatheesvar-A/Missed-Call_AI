"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { PasswordInput } from "@/components/auth/password-input";
import { SparkleIcon } from "@/components/ui/icons";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { formatAuthError, isEmailNotConfirmed } from "@/lib/auth-errors";
import { clearSessionCache } from "@/lib/session-cache";
import { isValidEmail } from "@/lib/validation";
import { safeNextPath } from "@/lib/safe-redirect";
import { getSupabaseBrowser } from "@/lib/supabase/client";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!isValidEmail(email)) return setError("Enter a valid email address.");
    if (!password) return setError("Enter your password.");

    setBusy(true);
    let authError: { status?: number; message?: string; code?: string } | null = null;
    try {
      const timeout = new Promise<never>((_, reject) =>
        setTimeout(() => reject(new Error("Failed to fetch")), 8000)
      );
      ({ error: authError } = await Promise.race([
        getSupabaseBrowser().auth.signInWithPassword({ email: email.trim(), password }),
        timeout,
      ]));
    } catch {
      authError = { message: "Failed to fetch" };
    }
    if (authError) {
      // A real account whose email was never verified goes to the code screen, not to a dead end.
      if (isEmailNotConfirmed(authError)) {
        await getSupabaseBrowser().auth.resend({ type: "signup", email: email.trim() }).catch(() => undefined);
        return router.push(`/verify?email=${encodeURIComponent(email.trim())}&sent=${Date.now()}`);
      }
      setError(formatAuthError(authError));
      setBusy(false);
      return;
    }
    clearSessionCache(); // a previous account may have used this tab; never let its data outlive it
    const next = safeNextPath(new URLSearchParams(window.location.search).get("next"));
    router.replace(next);
  }

  return (
    <form onSubmit={onSubmit} className="space-y-5" noValidate>
      <div>
        <div className="mb-4 inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-violet-50 to-indigo-50 px-3 py-1.5 text-xs font-semibold text-violet-700 ring-1 ring-inset ring-violet-200/60">
          <SparkleIcon className="h-3.5 w-3.5 text-violet-500" /> Your AI receptionist is ready.
        </div>
        <h1 className="text-[1.7rem] font-bold leading-tight tracking-[-0.03em] text-slate-900" style={{ fontFamily: "var(--font-display)" }}>Welcome back.</h1>
        <p className="mt-1.5 text-sm text-slate-500">Sign in to see the calls it handled while you were busy.</p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="space-y-4">
        <Field label="Email address" htmlFor="email">
          <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus placeholder="you@example.com" />
        </Field>
        <Field label="Password" htmlFor="password">
          <PasswordInput id="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required placeholder="••••••••" />
        </Field>
      </div>
      <div className="flex items-center justify-end">
        <Link href="/forgot-password" className="text-xs font-medium text-slate-500 hover:text-indigo-600 hover:underline transition-colors">
          Forgot password?
        </Link>
      </div>
      <Button type="submit" className="w-full !min-h-10 !text-[0.9rem]" loading={busy}>
        Sign in
      </Button>
      <div className="relative">
        <div className="absolute inset-0 flex items-center"><div className="w-full border-t border-slate-200" /></div>
        <div className="relative flex justify-center text-xs"><span className="bg-white px-3 text-slate-400">New here?</span></div>
      </div>
      <p className="text-center text-sm text-slate-600">
        <Link href="/signup" className="font-semibold text-indigo-600 hover:text-indigo-700 hover:underline transition-colors">
          Create a free account →
        </Link>
      </p>
    </form>
  );
}
