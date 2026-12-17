"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { BookingCard } from "@/components/appointments/booking-card";
import { EraseCustomerCard } from "@/components/leads/erase-customer-card";
import { LeadEditForm, type SaveMessage } from "@/components/leads/lead-edit-form";
import { QualificationCard } from "@/components/leads/qualification-card";
import { Card, ErrorState, LoadingBlock, Notice, Select } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/status-badge";
import { apiFetch, ApiError, describeError } from "@/lib/api/client";
import { useLead, useMe } from "@/lib/api/hooks";
import type { Lead, LeadStatus } from "@/lib/api/types";
import {
  formatDateTime, formatPhone, LEAD_STATUSES, leadName, SOURCE_LABELS, STATUS_LABELS,
} from "@/lib/format";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2 text-sm">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-right text-slate-900">{children}</dd>
    </div>
  );
}

export default function LeadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { mutate } = useSWRConfig();
  const { data: me } = useMe();
  const { data: lead, error, isLoading, mutate: reload } = useLead(id);
  const role = me?.memberships[0]?.role;
  const canErase = role === "owner" || role === "admin";
  const [statusError, setStatusError] = useState<string | null>(null);
  const [savingStatus, setSavingStatus] = useState(false);
  const [saveMessage, setSaveMessage] = useState<SaveMessage | null>(null);

  if (isLoading) return <LoadingBlock />;
  if (error instanceof ApiError && error.status === 404) {
    return (
      <Card>
        <div className="py-8 text-center">
          <p className="text-sm font-medium text-slate-900">Lead not found</p>
          <Link href="/leads" className="mt-2 inline-block text-sm text-indigo-600 hover:underline">
            Back to leads
          </Link>
        </div>
      </Card>
    );
  }
  if (error || !lead) return <ErrorState error={error} onRetry={() => reload()} />;

  async function changeStatus(status: LeadStatus) {
    setSavingStatus(true);
    setStatusError(null);
    try {
      const updated = await apiFetch<Lead>(`/leads/${id}`, { method: "PATCH", body: { status } });
      await reload(updated, { revalidate: false });
      await mutate((key) => Array.isArray(key) && ["/leads", "/dashboard/summary"].includes(key[0] as string));
    } catch (err) {
      setStatusError(describeError(err));
    } finally {
      setSavingStatus(false);
    }
  }

  return (
    <>
      <Link href="/leads" className="mb-3 inline-block text-sm text-slate-500 hover:text-slate-700">
        ← All leads
      </Link>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 sm:text-2xl">{leadName(lead)}</h1>
          <p className="mt-1 text-sm text-slate-500">
            <a href={`tel:${lead.customer.phone}`} className="hover:underline">
              {formatPhone(lead.customer.phone)}
            </a>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge status={lead.status} />
          <Select
            aria-label="Change status"
            value={lead.status}
            disabled={savingStatus}
            onChange={(e) => changeStatus(e.target.value as LeadStatus)}
            className="w-40"
          >
            {LEAD_STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {statusError && (
        <div className="mb-4">
          <Notice tone="error">{statusError}</Notice>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Job details" description="Filled in by the AI assistant; edit if anything is wrong." className="lg:col-span-2">
          {/* Re-initialise only when an editable field changes (not on unrelated updates such as a repeat missed call). */}
          <LeadEditForm
            key={JSON.stringify([lead.customer_name, lead.service_type, lead.location, lead.preferred_date, lead.preferred_time])}
            lead={lead}
            message={saveMessage}
            onMessage={setSaveMessage}
          />
        </Card>

        <div className="space-y-5">
          <Card title="Call">
            <dl className="-my-2 divide-y divide-slate-100">
              <Row label="Source">{SOURCE_LABELS[lead.source] ?? lead.source}</Row>
              <Row label="Missed at">{formatDateTime(lead.missed_call_at)}</Row>
              <Row label="Call ID">
                <span className="break-all font-mono text-xs">{lead.source_call_id ?? "—"}</span>
              </Row>
              <Row label="Created">{formatDateTime(lead.created_at)}</Row>
            </dl>
          </Card>
          <BookingCard leadId={lead.id} canManage />
          <QualificationCard lead={lead} />
          <Card title="Conversation">
            {lead.conversation_id ? (
              <Link href={`/conversations/${lead.conversation_id}`} className="text-sm font-medium text-indigo-600 hover:underline">
                Open conversation →
              </Link>
            ) : (
              <p className="text-sm text-slate-500">No conversation yet. It starts once the customer is messaged.</p>
            )}
          </Card>
          {canErase && <EraseCustomerCard customerId={lead.customer.id} phone={lead.customer.phone} />}
        </div>
      </div>
    </>
  );
}
