"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { Button, Card, Notice, cx } from "@/components/ui/primitives";
import { ACTION_LABEL, PriorityBadge, StageBadge } from "@/components/ui/status-badge";
import { apiFetch, describeError } from "@/lib/api/client";
import type { Lead, QualificationReason, QualificationRules } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

const KIND_STYLE: Record<QualificationReason["kind"], string> = {
  met: "text-emerald-700",
  partial: "text-amber-700",
  unmet: "text-slate-500",
  not_applicable: "text-slate-500",
  missing: "text-amber-800",
  blocker: "text-rose-700",
  stage: "text-slate-900",
};
const KIND_MARK: Record<QualificationReason["kind"], string> = {
  met: "✓",
  partial: "◐",
  unmet: "✗",
  not_applicable: "–",
  missing: "!",
  blocker: "⛔",
  stage: "",
};

function ScoreBar({ score }: { score: number }) {
  const tone = score >= 70 ? "bg-emerald-500" : score >= 40 ? "bg-amber-500" : "bg-slate-400";
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <p className="text-3xl font-semibold text-slate-900" data-testid="qualification-score">
          {score}
          <span className="text-base font-normal text-slate-500"> / 100</span>
        </p>
      </div>
      <div className="mt-2 h-2 rounded-full bg-slate-100" role="progressbar" aria-valuenow={score} aria-valuemin={0} aria-valuemax={100} aria-label="Qualification score">
        <div className={cx("h-2 rounded-full", tone)} style={{ width: `${score}%` }} />
      </div>
    </div>
  );
}

/** Score, stage and the reasons behind them. Everything shown here is computed by backend rules. */
export function QualificationCard({ lead }: { lead: Lead }) {
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<QualificationRules | null>(null);

  const [summary, ...rest] = lead.qualification_reasons;
  const extras = rest.filter((r) => r.kind === "blocker" || r.kind === "missing");
  const factors = rest.filter((r) => !["blocker", "missing", "stage"].includes(r.kind));

  async function recalc() {
    setBusy(true);
    setError(null);
    try {
      const updated = await apiFetch<Lead>(`/leads/${lead.id}/requalify`, { method: "POST" });
      await mutate([`/leads/${lead.id}`, null], updated, { revalidate: false });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  async function loadRules(open: boolean) {
    if (open && !rules) {
      try {
        setRules(await apiFetch<QualificationRules>("/qualification/rules"));
      } catch {
        /* the explanation is optional */
      }
    }
  }

  return (
    <Card
      title="Qualification"
      actions={
        <Button variant="ghost" className="px-2 py-1 text-xs" loading={busy} onClick={recalc}>
          Recalculate
        </Button>
      }
    >
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-1.5"><PriorityBadge priority={lead.priority} reason={lead.priority_reason} /><StageBadge stage={lead.qualification_state} /></span>
          <span className="text-xs text-slate-500">rules v{lead.qualification_rules_version ?? "?"}</span>
        </div>
        <ScoreBar score={lead.qualification_score ?? 0} />
        {lead.recommended_action && (
          <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700" data-testid="recommended-action">
            <span className="font-medium text-slate-900">Next step: {ACTION_LABEL[lead.recommended_action]}.</span> {lead.priority_reason}
          </p>
        )}
        {summary && <p className="text-sm text-slate-700">{summary.text}</p>}
        {extras.map((r) => (
          <p key={r.code} className={cx("text-sm", KIND_STYLE[r.kind])}>
            {KIND_MARK[r.kind]} {r.text}
          </p>
        ))}

        <details>
          <summary className="cursor-pointer text-sm font-medium text-indigo-600">Why this score?</summary>
          <ul className="mt-2 space-y-1.5">
            {factors.map((r) => (
              <li key={r.code} className={cx("flex items-start justify-between gap-3 text-sm", KIND_STYLE[r.kind])}>
                <span>
                  {KIND_MARK[r.kind]} {r.text}
                </span>
                <span className="shrink-0 tabular-nums">{r.kind === "not_applicable" ? "n/a" : `${r.points}/${r.max}`}</span>
              </li>
            ))}
          </ul>
        </details>

        <details onToggle={(e) => loadRules((e.currentTarget as HTMLDetailsElement).open)}>
          <summary className="cursor-pointer text-sm font-medium text-indigo-600">How scoring works</summary>
          {rules && (
            <div className="mt-2 space-y-2 text-xs text-slate-600">
              <p>
                Qualified = all 5 visit details on file and a score of at least {rules.qualified_min_score}. Factors: {rules.factors.map((f) => `${f.label} (${f.points})`).join(", ")}.
              </p>
              <p>Only these disqualify a lead: {rules.blockers.join("; ").toLowerCase()}.</p>
              {rules.notes.map((n) => (
                <p key={n}>{n}</p>
              ))}
            </div>
          )}
        </details>

        <p className="text-xs text-slate-500">
          The score shows how complete and serviceable a request is. It does not predict whether the customer will buy.
          {lead.qualification_evaluated_at ? ` Updated ${formatDateTime(lead.qualification_evaluated_at)}.` : ""}
        </p>
        {error && <Notice tone="error">{error}</Notice>}
      </div>
    </Card>
  );
}
