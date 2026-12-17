"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button, Field, Input, Notice } from "@/components/ui/primitives";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { isValidEmail } from "@/lib/validation";

export default function ForgotPasswordPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!isValidEmail(email)) return setError("Enter a valid email address.");
    setBusy(true);
    const { error: authError } = await getSupabaseBrowser().auth.resetPasswordForEmail(email.trim());
    setBusy(false);
    // Rate limits are worth telling the person about; anything else looks the same whether or not the
    // account exists, so this page cannot be used to find out who has an account.
    if (authError && (authError.status === 429 || /rate limit|seconds/i.test(authError.message))) {
      return setError("Too many requests. Please wait a minute and try again.");
    }
    router.push(`/reset-password?email=${encodeURIComponent(email.trim())}&sent=1`);
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Reset your password</h1>
        <p className="mt-1 text-sm text-slate-500">Enter your email. If there is an account, we will send a 6-digit code.</p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label="Email" htmlFor="email">
        <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      </Field>
      <Button type="submit" className="w-full" loading={busy}>
        Send code
      </Button>
      <p className="text-center text-sm text-slate-500">
        <Link href="/login" className="font-medium text-indigo-600 hover:underline">
          Back to sign in
        </Link>
      </p>
    </form>
  );
}
