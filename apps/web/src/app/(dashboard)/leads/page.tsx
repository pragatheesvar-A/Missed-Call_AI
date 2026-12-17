"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { apiFetch } from "@/lib/api/client";
import { downloadCsv, toCsv } from "@/lib/csv";
import { LoadDemoDataButton, SimulateMissedCallButton } from "@/components/dev-tools";
import { LeadPanel } from "@/components/leads/lead-panel";
import { Pill, ScoreRing, Segmented } from "@/components/ui/data";
import { ChevronRightIcon, SearchIcon, UsersIcon } from "@/components/ui/icons";
import { Button, Card, EmptyState, ErrorState, Input, LoadingBlock, PageHeader, Select } from "@/components/ui/primitives";
import { PriorityBadge, StageBadge, StatusBadge } from "@/components/ui/status-badge";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { useDashboard, useLeads } from "@/lib/api/hooks";
import type { Lead, LeadStatus, Page, Stage } from "@/lib/api/types";
import { formatPhone, LEAD_STATUSES, leadName, SOURCE_LABELS, STATUS_LABELS, timeAgo } from "@/lib/format";

const PAGE_SIZE = 20;
type Tab = "all" | "new" | "qualified" | "urgent" | "booked";
const TAB_FILTER: Record<Tab, { status: LeadStatus | ""; stage: Stage | "" }> = {
  all: { status: "", stage: "" },
  new: { status: "new", stage: "" },
  qualified: { status: "qualified", stage: "" },
  urgent: { status: "", stage: "URGENT" },
  booked: { status: "booked", stage: "" },
};

export default function LeadsPage() {
  return (
    <Suspense fallback={<LoadingBlock rows={6} />}>
      <Leads />
    </Suspense>
  );
}

function Leads() {
  const params = useSearchParams();
  const [tab, setTab] = useState<Tab>("all");
  const [extraStatus, setExtraStatus] = useState<LeadStatus | "">("");
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [offset, setOffset] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const q = useDebouncedValue(search.trim(), 300);

  const summary = useDashboard();
  const f = TAB_FILTER[tab];
  const status = extraStatus || f.status;
  const { data, error, isLoading, isValidating, mutate } = useLeads({ status, stage: f.stage, q, limit: PAGE_SIZE, offset });
  const filtered = status !== "" || f.stage !== "" || q !== "";
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  async function exportCsv() {
    setExporting(true);
    setExportError(null);
    try {
      const all: Lead[] = [];
      for (let o = 0; o < 5000; o += 100) {
        const page = await apiFetch<Page<Lead>>("/leads", { query: { status, stage: f.stage, q, limit: 100, offset: o } });
        all.push(...page.items);
        if (all.length >= page.total || page.items.length === 0) break;
      }
      downloadCsv(
        `leads-${new Date().toISOString().slice(0, 10)}.csv`,
        toCsv(
          ["Name", "Phone", "Status", "Priority", "Score", "Service", "Location", "Preferred date", "Preferred time", "Source", "Created"],
          all.map((l) => [leadName(l), l.customer.phone, STATUS_LABELS[l.status] ?? l.status, l.priority ?? "", l.qualification_score ?? "", l.service_type, l.location, l.preferred_date, l.preferred_time, SOURCE_LABELS[l.source] ?? l.source, l.created_at]),
        ),
      );
    } catch {
      setExportError("Could not export leads. Please try again.");
    } finally {
      setExporting(false);
    }
  }

  const by = summary.data?.leads_by_status ?? {};
  const counts: Record<Tab, number | undefined> = {
    all: summary.data?.total_leads,
    new: by.new,
    qualified: by.qualified,
    urgent: summary.data?.leads_by_stage.URGENT,
    booked: by.booked,
  };

  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);

  return (
    <>
      <PageHeader title="Leads" description="Every missed call that became a customer conversation." actions={
        <>
          <Button variant="secondary" onClick={exportCsv} disabled={exporting || total === 0} title="Download the leads in this view as a CSV file">
            {exporting ? "Exporting…" : "Export CSV"}
          </Button>
          <SimulateMissedCallButton />
        </>
      }
      />
      {exportError && <p role="alert" className="mb-3 text-sm text-rose-700">{exportError}</p>}

      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <Segmented
          label="Lead filter"
          value={tab}
          onChange={(t) => {
            setTab(t);
            setExtraStatus("");
            setOffset(0);
          }}
          options={(["all", "new", "qualified", "urgent", "booked"] as Tab[]).map((t) => ({
            value: t,
            label: t[0].toUpperCase() + t.slice(1),
            count: counts[t],
          }))}
        />
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative sm:w-72">
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input
              type="search"
              placeholder="Search leads"
              aria-label="Search leads"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
              maxLength={100}
              className="pl-9"
            />
          </div>
          <Select
            aria-label="Filter by status"
            value={extraStatus}
            onChange={(e) => {
              setExtraStatus(e.target.value as LeadStatus | "");
              setOffset(0);
            }}
            className="sm:w-44"
          >
            <option value="">Any status</option>
            {LEAD_STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
          </Select>
        </div>
      </div>

      <Card className="[&>div]:!p-0">
        {isLoading ? (
          <div className="px-5"><LoadingBlock rows={6} /></div>
        ) : error ? (
          <ErrorState error={error} onRetry={() => mutate()} />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            icon={<UsersIcon className="h-6 w-6" />}
            title={filtered ? "No leads match your filters" : "Your recovered leads will appear here"}
            description={filtered ? "Try a different search or filter." : "When a missed call turns into a conversation, the customer shows up here with a score and a summary."}
            action={filtered ? undefined : <LoadDemoDataButton />}
          />
        ) : (
          <>
            <ul className="divide-y divide-line">
              {data.items.map((lead) => (
                <li key={lead.id}>
                  <button type="button" onClick={() => setOpenId(lead.id)} className="group flex w-full items-center gap-3 px-4 py-4 text-left transition-colors hover:bg-slate-50 sm:gap-4 sm:px-5">
                    <ScoreRing score={lead.qualification_score} size={48} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <p className="truncate text-sm font-semibold text-slate-900">{leadName(lead)}</p>
                        <StatusBadge status={lead.status} />
                        {lead.urgency === "emergency" && <Pill tone="danger">Urgent</Pill>}
                      </div>
                      <p className="mt-0.5 truncate text-sm text-slate-600">
                        {lead.service_type || SOURCE_LABELS[lead.source] || lead.source}
                        {lead.location ? ` · ${lead.location}` : ""}
                      </p>
                      {(lead.ai_summary || leadName(lead) !== formatPhone(lead.customer.phone)) && (
                        <p className="mt-0.5 truncate text-xs text-slate-500">
                          {lead.ai_summary ?? formatPhone(lead.customer.phone)}
                        </p>
                      )}
                    </div>
                    <div className="hidden shrink-0 text-right md:block">
                      <span className="inline-flex items-center gap-1.5"><PriorityBadge priority={lead.priority} reason={lead.priority_reason} />
                      <StageBadge stage={lead.qualification_state} /></span>
                      <p className="mt-1 text-xs text-slate-500">Active {timeAgo(lead.updated_at)}</p>
                    </div>
                    <ChevronRightIcon className="h-4 w-4 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-slate-500" />
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex items-center justify-between border-t border-line px-4 py-3 text-sm text-slate-500 sm:px-5">
              <span aria-live="polite" className="tnum">
                {from}–{to} of {total}
                {isValidating ? " · updating…" : ""}
              </span>
              <div className="flex gap-2">
                <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
                <Button variant="secondary" disabled={to >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
              </div>
            </div>
          </>
        )}
      </Card>

      <LeadPanel leadId={openId} onClose={() => setOpenId(null)} />
    </>
  );
}
