"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button, Card, Field, Input, Notice } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { apiFetch, describeError } from "@/lib/api/client";
import type { ErasureOut } from "@/lib/api/types";
import { formatPhone } from "@/lib/format";

/**
 * A data-subject erasure request (e.g. under India's DPDP Act): permanently deletes this customer and
 * everything hung off them - leads, conversations, messages, appointments, call-log rows. The backend
 * (DELETE /privacy/customers/{id}) already enforced this correctly; this card is the only way to reach
 * it, so a customer's "forget me" request could not actually be carried out from the product before.
 */
export function EraseCustomerCard({ customerId, phone }: { customerId: string; phone: string }) {
  const router = useRouter();
  const toast = useToast();
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = confirmText.trim() === phone;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiFetch<ErasureOut>(`/privacy/customers/${customerId}`, { method: "DELETE" });
      const total = result.leads + result.conversations + result.messages + result.appointments + result.calls + result.notifications;
      toast({ title: "Customer data erased", description: `${total} record${total === 1 ? "" : "s"} permanently deleted.`, tone: "success" });
      router.replace("/leads");
    } catch (err) {
      setError(describeError(err));
      setBusy(false);
    }
  }

  return (
    <Card title="Danger zone" description="Permanently erase this customer's data, e.g. in response to a deletion request.">
      <form onSubmit={onSubmit} className="space-y-3" noValidate>
        <p className="text-sm text-slate-600">
          Deletes this customer and every lead, conversation, message and appointment tied to their number. This cannot be
          undone.
        </p>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label={`Type ${formatPhone(phone)} to confirm`} htmlFor="erase-confirm">
          <Input id="erase-confirm" value={confirmText} onChange={(e) => setConfirmText(e.target.value)} autoComplete="off" />
        </Field>
        <Button type="submit" variant="danger" disabled={!ready} loading={busy}>
          Erase this customer&apos;s data
        </Button>
      </form>
    </Card>
  );
}
