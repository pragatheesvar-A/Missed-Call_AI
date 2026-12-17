"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { Button, Notice } from "@/components/ui/primitives";
import { PhoneMissedIcon } from "@/components/ui/icons";
import { apiFetch, describeError } from "@/lib/api/client";
import type { MissedCallResult } from "@/lib/api/types";
import { devToolsEnabled } from "@/lib/env";

const LIVE_PREFIXES = ["/leads", "/dashboard", "/conversations", "/calls", "/appointments", "/insights", "/businesses"];

function useRefreshLists() {
  const { mutate } = useSWRConfig();
  return () =>
    mutate(
      (key) =>
        Array.isArray(key) &&
        typeof key[0] === "string" &&
        LIVE_PREFIXES.some((prefix) => (key[0] as string).startsWith(prefix)),
    );
}

/**
 * Triggers the same server-side code path the missed-call webhook uses. The webhook signing
 * secret never reaches the browser; the API only allows this outside production.
 */
export function SimulateMissedCallButton() {
  const refresh = useRefreshLists();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  if (!devToolsEnabled) return null;

  async function simulate() {
    setBusy(true);
    setMessage(null);
    try {
      const result = await apiFetch<MissedCallResult>("/dev/simulate-missed-call", {
        method: "POST",
        body: {},
      });
      await refresh();
      setMessage({
        tone: "success",
        text: result.lead_created ? "Missed call received. New lead created." : "Missed call received.",
      });
    } catch (error) {
      setMessage({ tone: "error", text: describeError(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <Button variant="secondary" onClick={simulate} loading={busy}>
        <PhoneMissedIcon className="h-4 w-4" /> Test missed call
      </Button>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
    </div>
  );
}

export function LoadDemoDataButton() {
  const refresh = useRefreshLists();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!devToolsEnabled) return null;

  async function load() {
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/dev/seed-demo-data", { method: "POST" });
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-center gap-2">
      <Button variant="secondary" onClick={load} loading={busy}>
        Load demo data
      </Button>
      {error && <Notice tone="error">{error}</Notice>}
    </div>
  );
}
