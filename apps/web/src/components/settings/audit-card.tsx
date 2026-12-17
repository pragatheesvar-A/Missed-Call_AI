"use client";

import { Card, EmptyState, ErrorState, LoadingBlock } from "@/components/ui/primitives";
import { useAudit } from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

export const AUDIT_LABELS: Record<string, string> = {
  "settings.updated": "Changed settings",
  "business.updated": "Changed the business profile",
  "billing.checkout_started": "Started a subscription checkout",
  "billing.plan_change_requested": "Asked to change plan",
  "billing.cancellation_requested": "Asked to cancel the subscription",
  "whatsapp.channel_saved": "Connected or changed the WhatsApp number",
  "whatsapp.channel_removed": "Removed the WhatsApp number",
  "telephony.number_saved": "Connected or changed the phone number",
  "telephony.number_removed": "Removed the phone number",
  "telephony.consent_confirmed": "Confirmed caller consent for WhatsApp follow-up",
  "telephony.consent_withdrawn": "Withdrew caller consent",
  "privacy.customer_erased": "Erased a customer and their data",
};

/** Who changed what, newest first. Names of fields only: never values, passwords, codes or messages. */
export function AuditCard() {
  const { data, error, isLoading, mutate } = useAudit(true);
  return (
    <Card title="Activity log" description="Security- and billing-relevant changes made in your business. Only owners and admins can see this.">
      {isLoading ? (
        <LoadingBlock rows={3} />
      ) : error || !data ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : data.items.length === 0 ? (
        <EmptyState title="Nothing recorded yet" description="Changes to settings, numbers, billing and customer data will appear here." />
      ) : (
        <ul className="-my-2 divide-y divide-line" aria-label="Recent activity" data-testid="audit-list">
          {data.items.map((event) => {
            const fields = Array.isArray(event.metadata.fields) ? (event.metadata.fields as string[]) : [];
            return (
              <li key={event.id} className="py-2.5">
                <p className="text-sm font-medium text-slate-900">{AUDIT_LABELS[event.action] ?? event.action}</p>
                <p className="text-xs text-slate-500">
                  {event.actor_role ?? "someone"} · {formatDateTime(event.created_at)}
                  {fields.length > 0 ? ` · ${fields.join(", ")}` : ""}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
