"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { CalendarIcon } from "@/components/ui/icons";
import { apiFetch } from "@/lib/api/client";
import { useCalendarStatus } from "@/lib/api/hooks";
import type { ConnectUrl } from "@/lib/api/types";
import { cx } from "@/components/ui/primitives";

export function CalendarBanner() {
  const cal = useCalendarStatus();
  const [busy, setBusy] = useState(false);
  const pathname = usePathname();
  const [dismissed, setDismissed] = useStoredFlag("mc:calendar-banner-dismissed");

  // Not while loading, once connected, after the owner dismissed it (remembered), or on pages that already
  // carry their own calendar prompt (the dashboard checklist, appointments, settings).
  const ownPrompt = ["/dashboard", "/appointments", "/settings"].some((p) => pathname === p || pathname.startsWith(`${p}/`));
  if (cal.isLoading || cal.data?.connected || dismissed || ownPrompt) return null;

  async function connect() {
    setBusy(true);
    try {
      const { url } = await apiFetch<ConnectUrl>("/integrations/google/connect?return_to=settings", { method: "POST" });
      window.location.assign(url);
    } catch {
      setBusy(false);
    }
  }

  return (
    <div className="mb-5 flex items-center justify-between gap-3 rounded-xl border border-indigo-200/80 bg-indigo-50/70 px-4 py-3 shadow-[inset_0_1px_0_rgb(255_255_255/0.8)] animate-fade-in">
      <div className="flex items-center gap-3">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-100 text-indigo-600">
          <CalendarIcon className="h-4 w-4" />
        </span>
        <p className="text-sm text-indigo-900">
          <span className="font-medium">Connect Google Calendar</span>
          <span className="ml-1.5 text-indigo-700">so your AI can book appointments automatically.</span>
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={connect}
          disabled={busy}
          className={cx(
            "rounded-lg bg-indigo-600 px-3.5 py-1.5 text-sm font-semibold text-white shadow-sm transition",
            "hover:bg-indigo-500 disabled:opacity-60",
          )}
        >
          {busy ? "Connecting…" : "Connect"}
        </button>
        <button
          type="button"
          onClick={() => setDismissed(true)}
          aria-label="Dismiss"
          className="rounded-lg p-1.5 text-indigo-400 transition hover:bg-indigo-100 hover:text-indigo-600"
        >
          ✕
        </button>
      </div>
    </div>
  );
}
