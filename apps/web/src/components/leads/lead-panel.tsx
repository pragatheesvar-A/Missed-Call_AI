"use client";

import Link from "next/link";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { BookingCard } from "@/components/appointments/booking-card";
import { QualificationCard } from "@/components/leads/qualification-card";
import { AiBadge, Avatar, ScoreRing, scoreTone } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import { ChatIcon, PhoneIcon, SparkleIcon } from "@/components/ui/icons";
import { Button, ErrorState, LoadingBlock, Notice, Select, linkButton } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/status-badge";
import { useToast } from "@/components/ui/toast";
import { apiFetch, describeError } from "@/lib/api/client";
import { useLead, useMe } from "@/lib/api/hooks";
import type { Lead, LeadStatus } from "@/lib/api/types";
import { formatDateTime, formatPhone, LEAD_STATUSES, leadName, SOURCE_LABELS, STATUS_LABELS } from "@/lib/format";

/** Audit-friendly timeline built from the lead's own timestamps: what happened and when. */
export function leadTimeline(lead: Lead): { at: string; text: string; ai?: boolean }[] {
  const items: { at: string | null; text: string; ai?: boolean }[] = [
    { at: lead.missed_call_at, text: "Missed call detected" },
    { at: lead.first_response_at, text: "AI follow-up sent", ai: true },
    { at: lead.qualified_at, text: "Lead qualified", ai: true },
    { at: lead.closed_at, text: "Lead closed" },
  ];
  if (!lead.missed_call_at) items.unshift({ at: lead.created_at, text: `Lead created (${SOURCE_LABELS[lead.source] ?? lead.source})` });
  return items
    .filter((i): i is { at: string; text: string; ai?: boolean } => !!i.at)
    .sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());
}

export function LeadPanel({ leadId, onClose }: { leadId: string | null; onClose: () => void }) {
  const { data: lead, error, mutate } = useLead(leadId ?? undefined);
  const { data: me } = useMe();
  const { mutate: refreshAll } = useSWRConfig();
  const toast = useToast();
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmClose, setConfirmClose] = useState(false);
  const canManage = ["owner", "admin", "agent"].includes(me?.memberships[0]?.role ?? "");

  async function setStatus(status: LeadStatus) {
    if (!lead) return;
    setSaving(true);
    setProblem(null);
    try {
      const updated = await apiFetch<Lead>(`/leads/${lead.id}`, { method: "PATCH", body: { status } });
      await mutate(updated, { revalidate: false });
      await refreshAll((key) => Array.isArray(key) && ["/leads", "/dashboard/summary"].includes(key[0] as string));
      toast({ title: `Lead marked ${STATUS_LABELS[status].toLowerCase()}` });
      setConfirmClose(false);
    } catch (err) {
      setProblem(describeError(err));
    } finally {
      setSaving(false);
    }
  }

  const name = lead ? leadName(lead) : "Lead";
  return (
    <Drawer
      open={!!leadId}
      onClose={() => {
        setConfirmClose(false);
        setProblem(null);
        onClose();
      }}
      title={name}
      subtitle={lead ? formatPhone(lead.customer.phone) : undefined}
      width="md:max-w-2xl"
      footer={
        lead && (
          <div className="flex flex-wrap items-center gap-2">
            {lead.conversation_id && (
              <Link href={`/conversations/${lead.conversation_id}`} className={linkButton("secondary")}>
                <ChatIcon className="h-4 w-4" /> Message
              </Link>
            )}
            <a href={`tel:${lead.customer.phone}`} className={linkButton("secondary")}>
              <PhoneIcon className="h-4 w-4" /> Call
            </a>
            <a
              href={`https://wa.me/${lead.customer.phone.replace(/\D/g, "")}`}
              target="_blank"
              rel="noopener noreferrer"
              className={linkButton("secondary")}
              title="Open a WhatsApp chat with this customer in a new tab"
            >
              <ChatIcon className="h-4 w-4" /> WhatsApp
            </a>
            <Link href={`/leads/${lead.id}`} className={linkButton("ghost")}>Edit details</Link>
            {canManage && !confirmClose && lead.status !== "completed" && lead.status !== "lost" && (
              <Button variant="ghost" className="ml-auto text-rose-700 hover:bg-rose-50" onClick={() => setConfirmClose(true)}>
                Close lead
              </Button>
            )}
            {confirmClose && (
              <span className="ml-auto flex flex-wrap items-center gap-2" role="group" aria-label="Confirm closing this lead">
                <span className="text-sm text-slate-600">Close as:</span>
                <Button variant="secondary" loading={saving} onClick={() => setStatus("completed")}>Completed</Button>
                <Button variant="danger" loading={saving} onClick={() => setStatus("lost")}>Lost</Button>
                <Button variant="ghost" onClick={() => setConfirmClose(false)}>Cancel</Button>
              </span>
            )}
          </div>
        )
      }
    >
      {!leadId ? null : error ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : !lead ? (
        <LoadingBlock rows={5} />
      ) : (
        <div className="space-y-6">
          {problem && <Notice tone="error">{problem}</Notice>}

          <div className="flex items-center gap-4">
            <ScoreRing score={lead.qualification_score} size={72} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={lead.status} />
                <span className={`text-xs font-medium ${scoreTone(lead.qualification_score).text}`}>{scoreTone(lead.qualification_score).label} lead</span>
              </div>
              <p className="mt-1.5 text-sm text-slate-600">
                {[lead.service_type, lead.location].filter(Boolean).join(" · ") || "Details still being collected"}
              </p>
            </div>
            <Select aria-label="Change status" value={lead.status} disabled={saving || !canManage} onChange={(e) => setStatus(e.target.value as LeadStatus)} className="w-36 shrink-0">
              {LEAD_STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
            </Select>
          </div>

          <section className="rounded-xl border border-violet-100 bg-violet-50/50 p-4">
            <p className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-700">
              <SparkleIcon className="h-3.5 w-3.5" /> AI summary
            </p>
            <p className="text-sm leading-relaxed text-slate-800">
              {lead.ai_summary || "The assistant hasn't gathered enough to summarise yet."}
            </p>
          </section>

          <dl className="grid grid-cols-2 gap-x-4 gap-y-4 text-sm">
            <Item label="Preferred time">{[lead.preferred_date, lead.preferred_time].filter(Boolean).join(" · ") || "Not yet asked"}</Item>
            <Item label="Urgency">{lead.urgency ? lead.urgency[0].toUpperCase() + lead.urgency.slice(1) : "Not yet known"}</Item>
            <Item label="Source">{SOURCE_LABELS[lead.source] ?? lead.source}</Item>
            <Item label="Created">{formatDateTime(lead.created_at)}</Item>
          </dl>

          <section>
            <h3 className="mb-3 text-sm font-semibold text-slate-900">Timeline</h3>
            <ol className="relative space-y-3.5 before:absolute before:bottom-1 before:left-[5px] before:top-1 before:w-px before:bg-line">
              {leadTimeline(lead).map((e) => (
                <li key={e.text + e.at} className="relative pl-6">
                  <span className={`absolute left-0 top-1.5 h-[11px] w-[11px] rounded-full ring-4 ring-white ${e.ai ? "bg-violet-500" : "bg-indigo-500"}`} aria-hidden="true" />
                  <p className="flex items-center gap-2 text-sm text-slate-800">{e.text} {e.ai && <AiBadge />}</p>
                  <p className="tnum text-xs text-slate-500">{formatDateTime(e.at)}</p>
                </li>
              ))}
            </ol>
          </section>

          <BookingCard leadId={lead.id} canManage={canManage} />
          <QualificationCard lead={lead} />

          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Avatar name={leadName(lead)} size="sm" /> Customer data is only visible to your team.
          </div>
        </div>
      )}
    </Drawer>
  );
}

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-slate-900">{children}</dd>
    </div>
  );
}
