"use client";

import Link from "next/link";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { BoltIcon, CalendarIcon, ChatIcon, CheckIcon, ClockIcon, TargetIcon } from "@/components/ui/icons";
import { Button, Card, ErrorState, Notice, Skeleton, cx, linkButton } from "@/components/ui/primitives";
import { apiFetch, describeError } from "@/lib/api/client";
import { useActions } from "@/lib/api/hooks";
import type { ActionItem, ActionKind } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

const KIND: Record<ActionKind, { icon: typeof BoltIcon; tone: string; open: string }> = {
  urgent: { icon: BoltIcon, tone: "bg-rose-100 text-rose-700", open: "Open chat" },
  needs_person: { icon: ChatIcon, tone: "bg-amber-100 text-amber-800", open: "Reply" },
  approve_booking: { icon: CalendarIcon, tone: "bg-emerald-100 text-emerald-700", open: "Review" },
  qualified_waiting: { icon: TargetIcon, tone: "bg-indigo-100 text-indigo-700", open: "Open chat" },
  gone_quiet: { icon: ClockIcon, tone: "bg-slate-100 text-slate-600", open: "Open chat" },
};

/** Where the person goes to deal with an item. Approvals go to the appointments list, the rest to the chat. */
export function actionHref(item: ActionItem): string {
  if (item.kind === "approve_booking") return "/appointments";
  if (item.conversation_id) return `/conversations/${item.conversation_id}`;
  return item.lead_id ? `/leads/${item.lead_id}` : "/leads";
}

function Row({ item }: { item: ActionItem }) {
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmClose, setConfirmClose] = useState(false);
  const meta = KIND[item.kind];
  const Icon = meta.icon;

  async function closeLead() {
    if (!item.lead_id) return;
    if (!confirmClose) { setConfirmClose(true); return; }
    setConfirmClose(false);
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/leads/${item.lead_id}`, { method: "PATCH", body: { status: "unresponsive" } });
      await mutate((key) => Array.isArray(key) && ["/insights/actions", "/leads", "/dashboard/summary"].includes(key[0] as string));
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="py-3" data-testid={`action-${item.kind}`}>
      <div className="flex items-start gap-3">
        <span className={cx("mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", meta.tone)}>
          <Icon className="h-4 w-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-slate-900">{item.title}</p>
          <p className="text-xs text-slate-500">
            {item.detail}
            {item.since ? ` · ${timeAgo(item.since)}` : ""}
          </p>
          {error && <p className="mt-1 text-xs text-rose-700">{error}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {item.kind === "gone_quiet" && (
            confirmClose ? (
              <>
                <Button variant="danger" className="px-2 py-1 text-xs" loading={busy} onClick={closeLead}>Confirm</Button>
                <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setConfirmClose(false)}>Cancel</Button>
              </>
            ) : (
              <Button variant="ghost" className="px-2 py-1 text-xs" loading={busy} onClick={closeLead}>
                Close lead
              </Button>
            )
          )}
          <Link href={actionHref(item)} className={linkButton("secondary", "px-3 py-1 text-xs")}>
            {meta.open}
          </Link>
        </div>
      </div>
    </li>
  );
}

/** The few things that need a person right now, most important first. */
export function ActionQueue() {
  const { data, error, isLoading, mutate } = useActions();
  return (
    <Card title="Do this now" description="What needs you, most important first.">
      {isLoading ? (
        <div className="space-y-3" role="status" aria-label="Loading actions">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-12 rounded-lg" />
          ))}
        </div>
      ) : error || !data ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : data.items.length === 0 ? (
        <div className="flex items-center gap-3 py-2" data-testid="actions-empty">
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
            <CheckIcon className="h-4 w-4" />
          </span>
          <p className="text-sm text-slate-600">You&apos;re all caught up. Nothing needs you right now.</p>
        </div>
      ) : (
        <>
          <ul className="-my-3 divide-y divide-line" aria-label="Things that need you">
            {data.items.map((item, i) => (
              <Row key={`${item.kind}-${item.appointment_id ?? item.lead_id ?? i}`} item={item} />
            ))}
          </ul>
          {data.total > data.items.length && (
            <div className="mt-4">
              <Notice tone="info">
                {data.total - data.items.length} more need attention. Deal with these first, or see <Link className="underline" href="/leads">all leads</Link>.
              </Notice>
            </div>
          )}
        </>
      )}
    </Card>
  );
}
