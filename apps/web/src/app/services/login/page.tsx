"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { PasswordInput } from "@/components/auth/password-input";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { formatAuthError, isEmailNotConfirmed } from "@/lib/auth-errors";
import { isValidEmail } from "@/lib/validation";
import { getSupabaseBrowser } from "@/lib/supabase/client";

type Tab = "login" | "signup";

export default function CustomerAuthPage() {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("login");

  // Login state
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  // Signup state
  const [name, setName] = useState("");
  const [signupEmail, setSignupEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [signupPassword, setSignupPassword] = useState("");

  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function switchTab(t: Tab) {
    setTab(t);
    setError(null);
  }

  async function onLogin(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!isValidEmail(loginEmail)) return setError("Enter a valid email address.");
    if (!loginPassword) return setError("Enter your password.");
    setBusy(true);
    try {
      const { error: authError } = await getSupabaseBrowser().auth.signInWithPassword({
        email: loginEmail.trim(),
        password: loginPassword,
      });
      if (authError) {
        if (isEmailNotConfirmed(authError)) {
          await getSupabaseBrowser().auth.resend({ type: "signup", email: loginEmail.trim() }).catch(() => undefined);
          router.push(`/verify?email=${encodeURIComponent(loginEmail.trim())}&sent=${Date.now()}`);
          return;
        }
        setError(formatAuthError(authError));
        return;
      }
      router.replace("/services/welcome");
    } finally {
      setBusy(false);
    }
  }

  async function onSignup(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) return setError("Enter your name.");
    if (!isValidEmail(signupEmail)) return setError("Enter a valid email address.");
    if (phone && !/^[+\d][\d\s\-]{7,14}$/.test(phone.trim()))
      return setError("Enter a valid phone number (e.g. +91 98765 43210).");
    if (signupPassword.length < 8) return setError("Password must be at least 8 characters.");
    setBusy(true);
    try {
      const { error: authError } = await getSupabaseBrowser().auth.signUp({
        email: signupEmail.trim(),
        password: signupPassword,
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
      const { data } = await getSupabaseBrowser().auth.getSession();
      if (data.session) {
        router.replace("/services/welcome");
      } else {
        router.push(`/verify?email=${encodeURIComponent(signupEmail.trim())}&sent=${Date.now()}`);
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
          <div className="rounded-2xl border border-line bg-white shadow-card overflow-hidden">
            {/* Tab bar */}
            <div className="flex border-b border-slate-100">
              <button
                type="button"
                onClick={() => switchTab("login")}
                className={`flex-1 py-3.5 text-sm font-semibold transition-colors ${
                  tab === "login"
                    ? "text-indigo-600 border-b-2 border-indigo-600 bg-indigo-50/40"
                    : "text-slate-500 hover:text-slate-700"
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                onClick={() => switchTab("signup")}
                className={`flex-1 py-3.5 text-sm font-semibold transition-colors ${
                  tab === "signup"
                    ? "text-indigo-600 border-b-2 border-indigo-600 bg-indigo-50/40"
                    : "text-slate-500 hover:text-slate-700"
                }`}
              >
                Create account
              </button>
            </div>

            <div className="p-6 sm:p-8">
              {tab === "login" ? (
                <>
                  <div className="mb-6 text-center">
                    <p className="text-3xl mb-2">📍</p>
                    <h1 className="text-xl font-semibold text-slate-900">Welcome back</h1>
                    <p className="mt-1 text-sm text-slate-500">Sign in to find local services near you.</p>
                  </div>

                  {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}

                  <form onSubmit={onLogin} className="space-y-4" noValidate>
                    <Field label="Email" htmlFor="l-email">
                      <Input id="l-email" type="email" autoComplete="email" value={loginEmail}
                        onChange={(e) => setLoginEmail(e.target.value)} required autoFocus placeholder="you@example.com" />
                    </Field>
                    <Field label="Password" htmlFor="l-password">
                      <PasswordInput id="l-password" autoComplete="current-password" value={loginPassword}
                        onChange={(e) => setLoginPassword(e.target.value)} required />
                    </Field>
                    <div className="-mt-1 text-right text-sm">
                      <Link href="/forgot-password" className="font-medium text-slate-400 hover:text-indigo-600 hover:underline">
                        Forgot password?
                      </Link>
                    </div>
                    <Button type="submit" className="w-full" loading={busy}>
                      Sign in
                    </Button>
                  </form>
                </>
              ) : (
                <>
                  <div className="mb-6 text-center">
                    <p className="text-3xl mb-2">🔍</p>
                    <h1 className="text-xl font-semibold text-slate-900">Create your account</h1>
                    <p className="mt-1 text-sm text-slate-500">Find trusted local services near you. It&apos;s free.</p>
                  </div>

                  {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}

                  <form onSubmit={onSignup} className="space-y-4" noValidate>
                    <Field label="Your name" htmlFor="s-name">
                      <Input id="s-name" type="text" autoComplete="name" value={name}
                        onChange={(e) => setName(e.target.value)} required autoFocus placeholder="e.g. Priya" />
                    </Field>
                    <Field label="Email" htmlFor="s-email">
                      <Input id="s-email" type="email" autoComplete="email" value={signupEmail}
                        onChange={(e) => setSignupEmail(e.target.value)} required placeholder="you@example.com" />
                    </Field>
                    <Field label="Phone number" htmlFor="s-phone">
                      <Input id="s-phone" type="tel" autoComplete="tel" value={phone}
                        onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" />
                    </Field>
                    <Field label="Password" htmlFor="s-password">
                      <PasswordInput id="s-password" autoComplete="new-password" value={signupPassword}
                        onChange={(e) => setSignupPassword(e.target.value)} required />
                    </Field>
                    <p className="text-xs text-slate-400 -mt-1">Minimum 8 characters</p>
                    <Button type="submit" className="w-full" loading={busy}>
                      Create account
                    </Button>
                  </form>
                </>
              )}
            </div>
          </div>

          <p className="mt-4 text-center text-xs text-slate-400">
            Are you a business?{" "}
            <Link href="/login" className="text-indigo-500 hover:underline">Business sign in</Link>
            {" · "}
            <Link href="/signup" className="text-indigo-500 hover:underline">Business sign up</Link>
          </p>
        </div>
      </main>
    </div>
  );
}
