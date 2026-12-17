"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { OtpInput } from "@/components/auth/otp-input";
import { AuditCard } from "@/components/settings/audit-card";
import { Button, Card, Field, Input, Notice } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { formatAuthError } from "@/lib/auth-errors";
import { clearSessionCache } from "@/lib/session-cache";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { OTP_LENGTH, passwordProblem } from "@/lib/validation";

type Message = { tone: "success" | "error" | "info"; text: string };

/** Your own sign-in security: change password (with an emailed code when the server asks for one) and end sessions. */
export function SecurityCard({ canSeeAudit = false }: { canSeeAudit?: boolean }) {
  const router = useRouter();
  const toast = useToast();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [nonce, setNonce] = useState<string | null>(null); // set once the server asked us to confirm by email
  const [busy, setBusy] = useState<"password" | "others" | "all" | null>(null);
  const [message, setMessage] = useState<Message | null>(null);

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    setMessage(null);
    const problem = passwordProblem(password);
    if (problem) return setMessage({ tone: "error", text: problem });
    if (password !== confirm) return setMessage({ tone: "error", text: "The two passwords do not match." });
    if (nonce !== null && nonce.length !== OTP_LENGTH) return setMessage({ tone: "error", text: `Enter the ${OTP_LENGTH}-digit code we emailed you.` });

    setBusy("password");
    const supabase = getSupabaseBrowser();
    const { error } = await supabase.auth.updateUser(nonce ? { password, nonce } : { password });
    if (error && (error.code === "reauthentication_needed" || /reauthenticat/i.test(error.message))) {
      // The server wants proof it is really you: it emails a fresh code (a real email, never shown on screen).
      await supabase.auth.reauthenticate();
      setBusy(null);
      setNonce("");
      return setMessage({ tone: "info", text: "For your security we emailed you a 6-digit code. Enter it below to finish." });
    }
    setBusy(null);
    if (error) return setMessage({ tone: "error", text: formatAuthError(error) });
    setPassword("");
    setConfirm("");
    setNonce(null);
    setMessage({ tone: "success", text: "Password changed." });
    toast({ title: "Password changed", tone: "success" });
  }

  async function signOut(scope: "others" | "global") {
    setMessage(null);
    setBusy(scope === "others" ? "others" : "all");
    const { error } = await getSupabaseBrowser().auth.signOut({ scope });
    setBusy(null);
    if (error) return setMessage({ tone: "error", text: formatAuthError(error) });
    if (scope === "global") {
      clearSessionCache(); // this device's own session ended too; the next sign-in must not see stale data
      return router.replace("/login");
    }
    setMessage({ tone: "success", text: "Every other device has been signed out." });
  }

  return (
    <div className="space-y-5">
      <Card title="Change password" description="Use 10+ characters with upper-case, lower-case and numbers.">
        <form onSubmit={changePassword} className="max-w-md space-y-4" noValidate>
          {message && <Notice tone={message.tone}>{message.text}</Notice>}
          <Field label="New password" htmlFor="new-password">
            <Input id="new-password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <Field label="Repeat the new password" htmlFor="confirm-password">
            <Input id="confirm-password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </Field>
          {nonce !== null && (
            <div>
              <p className="mb-1.5 text-sm font-medium text-slate-700">Code from the email</p>
              <OtpInput value={nonce} onChange={setNonce} label="Six-digit confirmation code" />
            </div>
          )}
          <Button type="submit" loading={busy === "password"}>
            Change password
          </Button>
        </form>
      </Card>

      <Card title="Sessions" description="Where you are signed in. Ending a session signs that device out on its next request.">
        <div className="flex flex-wrap gap-3">
          <Button variant="secondary" loading={busy === "others"} onClick={() => signOut("others")}>
            Sign out other devices
          </Button>
          <Button variant="danger" loading={busy === "all"} onClick={() => signOut("global")}>
            Sign out everywhere
          </Button>
        </div>
        <p className="mt-3 text-xs text-slate-500">If you think someone else has your password, change it and then sign out everywhere.</p>
      </Card>
      {canSeeAudit && <AuditCard />}
    </div>
  );
}
