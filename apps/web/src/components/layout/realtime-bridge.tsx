"use client";

import { useEffect } from "react";
import { useSWRConfig } from "swr";
import { cx } from "@/components/ui/primitives";
import { useLiveStatus } from "@/hooks/use-realtime";
import { useMe } from "@/lib/api/hooks";
import { RealtimeSync, type RealtimeClient } from "@/lib/realtime";
import { getSupabaseBrowser } from "@/lib/supabase/client";

/** Opens the live stream for the signed-in member's business and closes it on sign-out. Renders the connection light. */
export function RealtimeBridge() {
  const { mutate } = useSWRConfig();
  const { data: me } = useMe();
  const businessId = me?.memberships[0]?.business_id;
  const status = useLiveStatus();

  useEffect(() => {
    if (!businessId) return;
    const sync = new RealtimeSync(getSupabaseBrowser() as unknown as RealtimeClient, (matcher) => mutate(matcher));
    sync.start(businessId);
    return () => sync.stop();
  }, [businessId, mutate]);

  const label = status === "live" ? "Live" : status === "offline" ? "Reconnecting…" : "Connecting…";
  return (
    <span
      role="status"
      aria-label={`Live updates: ${label}`}
      className="hidden items-center gap-1.5 text-xs text-slate-500 md:inline-flex"
      data-testid="live-indicator"
      data-status={status}
    >
      <span
        className={cx(
          "h-2 w-2 rounded-full transition-colors",
          status === "live" ? "bg-emerald-500" : status === "offline" ? "animate-pulse bg-amber-500" : "bg-slate-300",
        )}
        aria-hidden="true"
      />
      <span className={cx(status === "live" && "sr-only")}>{label}</span>
    </span>
  );
}
