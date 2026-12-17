"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { BusinessForm } from "@/components/settings/business-form";
import { CalendarCard } from "@/components/settings/calendar-card";
import { PhoneCard } from "@/components/settings/phone-card";
import { PublicListingCard } from "@/components/settings/public-listing-card";
import { SecurityCard } from "@/components/settings/security-card";
import { SettingsForm, type SettingsSection } from "@/components/settings/settings-form";
import { VoiceSettingsCard } from "@/components/settings/voice-card";
import { WhatsAppCard } from "@/components/settings/whatsapp-card";
import { LiveDot } from "@/components/ui/data";
import { BoltIcon, CalendarIcon, CardIcon, ChatIcon, ClockIcon, CogIcon, PhoneIcon, ShieldIcon, SparkleIcon, UsersIcon } from "@/components/ui/icons";
import { ErrorState, LoadingBlock, PageHeader, cx } from "@/components/ui/primitives";
import { useBusiness, useCalendarStatus, useMe, useSettings, useWhatsAppStatus } from "@/lib/api/hooks";

type Section = "profile" | "services" | "hours" | "ai" | "voice" | "messaging" | "calendar" | "listing" | "security";

interface SectionGroup {
  title: string;
  items: { id: Section; label: string; icon: ReactNode }[];
}

const SECTION_GROUPS: SectionGroup[] = [
  {
    title: "General",
    items: [
      { id: "profile", label: "Business profile", icon: <CogIcon className="h-4 w-4" /> },
      { id: "services", label: "Services", icon: <UsersIcon className="h-4 w-4" /> },
      { id: "hours", label: "Working hours", icon: <ClockIcon className="h-4 w-4" /> },
    ],
  },
  {
    title: "AI Configuration",
    items: [
      { id: "ai", label: "AI assistant", icon: <SparkleIcon className="h-4 w-4" /> },
      { id: "voice", label: "AI Voice", icon: <PhoneIcon className="h-4 w-4" /> },
    ],
  },
  {
    title: "Channels & Booking",
    items: [
      { id: "messaging", label: "Messaging", icon: <ChatIcon className="h-4 w-4" /> },
      { id: "calendar", label: "Calendar", icon: <CalendarIcon className="h-4 w-4" /> },
      { id: "listing", label: "Public Listing", icon: <UsersIcon className="h-4 w-4" /> },
    ],
  },
  {
    title: "Security & Audit",
    items: [
      { id: "security", label: "Security", icon: <ShieldIcon className="h-4 w-4" /> },
    ],
  },
];
const FORM_SECTIONS: Section[] = ["services", "hours", "ai"];

function Connection({ label, on, onText, offText }: { label: string; on: boolean; onText: string; offText: string }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-line bg-white px-4 py-3.5 shadow-card transition-all hover:shadow-lift">
      <div className="flex items-center gap-2.5">
        <LiveDot tone={on ? "success" : "warning"} pulse={on} />
        <p className="text-sm font-semibold text-slate-800">{label}</p>
      </div>
      <span className={cx("text-xs font-semibold px-2 py-0.5 rounded-full ring-1 ring-inset", on ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-amber-50 text-amber-800 ring-amber-200")}>
        {on ? onText : offText}
      </span>
    </div>
  );
}

export default function SettingsPage() {
  const { data: me } = useMe();
  const business = useBusiness();
  const settings = useSettings();
  const wa = useWhatsAppStatus();
  const cal = useCalendarStatus();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab") as Section | null;
  const [section, setSection] = useState<Section>(() => {
    return tabParam && SECTION_GROUPS.some((g) => g.items.some((i) => i.id === tabParam))
      ? tabParam
      : "profile";
  });

  useEffect(() => {
    if (tabParam && SECTION_GROUPS.some((g) => g.items.some((i) => i.id === tabParam))) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSection(tabParam);
    }
  }, [tabParam]);
  const role = me?.memberships[0]?.role;
  const canEdit = role === "owner" || role === "admin";

  if (business.isLoading || settings.isLoading) return <LoadingBlock rows={5} />;
  if (business.error || !business.data) return <ErrorState error={business.error} onRetry={() => business.mutate()} />;
  if (settings.error || !settings.data) return <ErrorState error={settings.error} onRetry={() => settings.mutate()} />;

  const waOn = wa.data?.channel?.status === "active" || (wa.data?.provider === "simulated" && !!wa.data?.enabled);
  const formActive: SettingsSection | "none" = FORM_SECTIONS.includes(section) ? (section as SettingsSection) : "none";

  return (
    <>
      <PageHeader title="Settings" description="Configure your business profile, AI receptionist, booking channels and integrations." />

      <div className="mb-6 grid gap-3 sm:grid-cols-3">
        <Connection label="WhatsApp Channel" on={waOn} onText="Connected" offText="Not connected" />
        <Connection label="Google Calendar" on={!!cal.data?.connected} onText="Connected" offText="Not connected" />
        <Connection label="AI Assistant Engine" on={settings.data.ai_enabled} onText="Active" offText="Paused" />
      </div>

      <div className="grid gap-6 lg:grid-cols-[230px_1fr]">
        <nav aria-label="Settings sections" className="min-w-0 lg:sticky lg:top-24 lg:self-start">
          <div className="flex gap-4 overflow-x-auto pb-2 lg:flex-col lg:overflow-visible lg:pb-0 lg:space-y-4">
            {SECTION_GROUPS.map((group) => (
              <div key={group.title} className="shrink-0 space-y-1">
                <p className="hidden px-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400 lg:block">
                  {group.title}
                </p>
                <ul className="flex gap-1 lg:flex-col">
                  {group.items.map((s) => (
                    <li key={s.id} className="shrink-0">
                      <button
                        type="button"
                        onClick={() => setSection(s.id)}
                        aria-current={section === s.id ? "page" : undefined}
                        className={cx(
                          "flex min-h-10 w-full items-center gap-2.5 rounded-lg px-3 text-sm font-medium transition-colors",
                          section === s.id
                            ? "bg-indigo-50 text-indigo-700 shadow-sm ring-1 ring-inset ring-indigo-200"
                            : "text-slate-600 hover:bg-slate-100",
                        )}
                      >
                        {s.icon}
                        <span className="whitespace-nowrap">{s.label}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            <div className="hidden shrink-0 border-t border-line pt-3 space-y-1 lg:block">
              <p className="px-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Related
              </p>
              <Link href="/billing" className="flex min-h-10 items-center gap-2.5 rounded-lg px-3 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100">
                <CardIcon className="h-4 w-4" /> <span className="whitespace-nowrap">Billing &amp; Subscription</span>
              </Link>
              <Link href="/automations" className="flex min-h-10 items-center gap-2.5 rounded-lg px-3 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100">
                <BoltIcon className="h-4 w-4" /> Automations Pipeline
              </Link>
            </div>
          </div>
        </nav>


        <div className="min-w-0 space-y-5">
          {section === "profile" && (
            <BusinessForm key={business.data.id} business={business.data} canEdit={canEdit} onSaved={(b) => business.mutate(b, { revalidate: false })} />
          )}
          {section === "messaging" && (
            <>
              <PhoneCard canEdit={canEdit} />
              <WhatsAppCard canEdit={canEdit} />
            </>
          )}
          {section === "voice" && <VoiceSettingsCard />}
          {section === "calendar" && <CalendarCard canEdit={canEdit} />}
          {section === "listing" && <PublicListingCard canEdit={canEdit} />}
          {section === "security" && <SecurityCard canSeeAudit={canEdit} />}
          {/* One form holds services, hours and the assistant, so edits in any of them save together and are never lost when switching sections. */}
          <SettingsForm
            settings={settings.data}
            canEdit={canEdit}
            active={formActive}
            businessName={business.data.name}
            onSaved={(s) => settings.mutate(s, { revalidate: false })}
          />
        </div>
      </div>
    </>
  );
}
