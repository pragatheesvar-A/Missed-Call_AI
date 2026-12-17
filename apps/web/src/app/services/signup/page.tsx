"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { PasswordInput } from "@/components/auth/password-input";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { formatAuthError } from "@/lib/auth-errors";
import { isValidEmail } from "@/lib/validation";
import { getSupabaseBrowser } from "@/lib/supabase/client";

export default function CustomerSignupPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) return setError("Enter your name.");
    if (!isValidEmail(email)) return setError("Enter a valid email address.");
    if (phone && !/^[+\d][\d\s\-]{7,14}$/.test(phone.trim()))
      return setError("Enter a valid phone number (e.g. +91 98765 43210).");
    if (password.length < 8) return setError("Password must be at least 8 characters.");
    setBusy(true);
    try {
      const { error: authError } = await getSupabaseBrowser().auth.signUp({
        email: email.trim(),
        password,
        options: {
          data: {
            display_name: name.trim(),
            phone: phone.trim() || undefined,
          },
        },
      });
      if (authError) {
        setError(formatAuthError(authError));
        return;
      }
      // Auto-confirmed in local dev; production requires email OTP verification.
      const { data } = await getSupabaseBrowser().auth.getSession();
      if (data.session) {
        router.replace("/services/welcome");
      } else {
        router.push(`/verify?email=${encodeURIComponent(email.trim())}&sent=${Date.now()}&flow=customer`);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-dvh bg-slate-50 flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark />
          </Link>
          <Link href="/services" className="text-sm text-slate-500 hover:text-slate-800">
            Browse without signing in →
          </Link>
        </div>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-12">
        <div className="w-full max-w-md">
          <div className="rounded-2xl border border-line bg-white p-6 shadow-card sm:p-8">
            <div className="mb-6 text-center">
              <p className="text-3xl mb-2">🔍</p>
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Create your account</h1>
              <p className="mt-1 text-sm text-slate-500">Find trusted local services near you.</p>
            </div>

            {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}

            <form onSubmit={onSubmit} className="space-y-4" noValidate>
              <Field label="Your name" htmlFor="c-name">
                <Input id="c-name" type="text" autoComplete="name" value={name}
                  onChange={(e) => setName(e.target.value)} required autoFocus placeholder="e.g. Priya" />
              </Field>
              <Field label="Email" htmlFor="c-email">
                <Input id="c-email" type="email" autoComplete="email" value={email}
                  onChange={(e) => setEmail(e.target.value)} required placeholder="you@example.com" />
              </Field>
              <Field label="Phone number" htmlFor="c-phone">
                <Input id="c-phone" type="tel" autoComplete="tel" value={phone}
                  onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" />
              </Field>
              <Field label="Password" htmlFor="c-password">
                <PasswordInput id="c-password" autoComplete="new-password" value={password}
                  onChange={(e) => setPassword(e.target.value)} required />
              </Field>
              <p className="text-xs text-slate-400 -mt-1">Minimum 8 characters</p>
              <Button type="submit" className="w-full" loading={busy}>
                Create account
              </Button>
              <p className="text-center text-sm text-slate-500">
                Already have an account?{" "}
                <Link href="/services/login" className="font-medium text-indigo-600 hover:underline">
                  Sign in
                </Link>
              </p>
            </form>
          </div>

          <p className="mt-4 text-center text-xs text-slate-400">
            Are you a business?{" "}
            <Link href="/signup" className="text-indigo-500 hover:underline">Business sign up</Link>
          </p>
        </div>
      </main>
    </div>
  );
}
