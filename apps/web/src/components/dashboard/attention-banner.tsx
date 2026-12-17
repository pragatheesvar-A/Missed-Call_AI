"use client";

import Link from "next/link";
import { BoltIcon, CalendarIcon, ChatIcon, ClockIcon, TargetIcon } from "@/components/ui/icons";
import { cx, Skeleton } from "@/components/ui/primitives";
import { useActions } from "@/lib/api/hooks";
import type { ActionKind } from "@/lib/api/types";
import { actionHref } from "@/components/dashboard/action-queue";

const KIND_META: Record<ActionKind, { icon: typeof BoltIcon; bg: string; border: string }> = {
  urgent: { icon: BoltIcon, bg: "bg-rose-500/10", border: "border-rose-500/20" },
  needs_person: { icon: ChatIcon, bg: "bg-amber-500/10", border: "border-amber-500/20" },
  approve_booking: { icon: CalendarIcon, bg: "bg-emerald-500/10", border: "border-emerald-500/20" },
  qualified_waiting: { icon: TargetIcon, bg: "bg-indigo-500/10", border: "border-indigo-500/20" },
  gone_quiet: { icon: ClockIcon, bg: "bg-slate-500/10", border: "border-slate-500/20" },
};

/**
 * A compact attention strip that sits at the very top of the dashboard. It shows the count of items
 * needing human attention, and if urgent items exist, highlights the most important one with a direct
 * link. Built entirely from the same /insights/actions endpoint the ActionQueue uses.
 */
export function AttentionBanner() {
  const { data, isLoading } = useActions();

  if (isLoading) {
    return <Skeleton className="h-12 rounded-xl" />;
  }
  if (!data || data.items.length === 0) {
    return (
      <div
        className="flex items-center gap-3 rounded-xl border border-emerald-200/60 bg-gradient-to-r from-emerald-50/80 to-emerald-50/40 px-4 py-3"
        data-testid="attention-clear"
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-100 text-emerald-600">
          <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        </span>
        <p className="text-sm font-medium text-emerald-800">All clear — nothing needs your attention right now.</p>
      </div>
    );
  }

  const urgent = data.items.filter((i) => i.kind === "urgent");
  const top = data.items[0];
  const TopIcon = KIND_META[top.kind].icon;
  const topMeta = KIND_META[top.kind];

  return (
    <div
      className={cx(
        "flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3 transition-colors",
        urgent.length > 0
          ? "border-rose-200/60 bg-gradient-to-r from-rose-50/80 to-amber-50/40"
          : "border-amber-200/60 bg-gradient-to-r from-amber-50/80 to-amber-50/40",
      )}
      role="alert"
      data-testid="attention-banner"
    >
      <span className={cx("flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", topMeta.bg, topMeta.border, "border")}>
        <TopIcon className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-slate-900">
          {data.total} item{data.total === 1 ? "" : "s"} need{data.total === 1 ? "s" : ""} your attention
        </p>
        <p className="truncate text-xs text-slate-600">{top.title}</p>
      </div>
      <Link
        href={actionHref(top)}
        className="inline-flex items-center gap-1.5 rounded-lg bg-white/80 px-3 py-1.5 text-xs font-semibold text-slate-900 shadow-card ring-1 ring-slate-200/80 transition hover:bg-white hover:shadow-sm"
      >
        {urgent.length > 0 ? "Handle now" : "Review"}
      </Link>
    </div>
  );
}
