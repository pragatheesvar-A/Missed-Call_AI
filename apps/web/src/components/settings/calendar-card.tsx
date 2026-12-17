"use client";

import { useState } from "react";
import { Button, Card, LoadingBlock, Notice } from "@/components/ui/primitives";
import { Pill } from "@/components/ui/data";
import { apiFetch, describeError } from "@/lib/api/client";
import { useCalendarStatus } from "@/lib/api/hooks";
import type { CalendarStatus, ConnectUrl } from "@/lib/api/types";

function returnedFlag(): "connected" | "error" | null {
  if (typeof window === "undefined") return null;
  const value = new URLSearchParams(window.location.search).get("calendar");
  return value === "connected" || value === "error" ? value : null;
}

/** Connects the business's calendar. Google credentials stay on the server; the browser only follows a URL. */
export function CalendarCard({ canEdit }: { canEdit: boolean }) {
  const { data, error, isLoading, mutate } = useCalendarStatus();
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(() => {
    const flag = returnedFlag();
    if (flag === "connected") return { tone: "success", text: "Google Calendar connected." };
    if (flag === "error") return { tone: "error", text: "Google Calendar could not be connected. Please try again." };
    return null;
  });

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  const connectGoogle = () =>
    act(async () => {
      const { url } = await apiFetch<ConnectUrl>("/integrations/google/connect?return_to=settings", { method: "POST" });
      window.location.assign(url);
    });
  const connectMock = () =>
    act(async () => {
      const status = await apiFetch<CalendarStatus>("/integrations/calendar/connect-mock", { method: "POST" });
      await mutate(status, { revalidate: false });
      setMessage({ tone: "success", text: "Test calendar connected." });
    });
  const disconnect = () =>
    act(async () => {
      await apiFetch<void>("/integrations/calendar", { method: "DELETE" });
      await mutate();
      setMessage({ tone: "success", text: "Calendar disconnected. The assistant will no longer offer appointment times." });
    });

  const testConnection = async () => {
    setTesting(true);
    setMessage(null);
    try {
      const status = await apiFetch<CalendarStatus>("/integrations/calendar");
      await mutate(status, { revalidate: false });
      if (status.connected && status.status === "active") {
        setMessage({ tone: "success", text: "Calendar connection verified successfully. Slots are live." });
      } else {
        setMessage({ tone: "info", text: "Calendar is not active. Connect Google Calendar to enable live bookings." });
      }
    } catch (err) {
      setMessage({ tone: "error", text: describeError(err) });
    } finally {
      setTesting(false);
    }
  };

  const statusType: "CONNECTED" | "NOT CONNECTED" | "RECONNECT REQUIRED" | "ERROR" =
    !data?.connected ? "NOT CONNECTED"
    : data.last_error ? "ERROR"
    : data.provider === "google" && data.status !== "active" ? "RECONNECT REQUIRED"
    : "CONNECTED";

  const statusTone = {
    CONNECTED: "success" as const,
    "NOT CONNECTED": "neutral" as const,
    "RECONNECT REQUIRED": "warning" as const,
    ERROR: "danger" as const,
  }[statusType];

  return (
    <Card title="Calendar" description="Appointments are only confirmed to customers after the calendar accepts them.">
      <div className="space-y-4">
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        {isLoading && <LoadingBlock />}
        {error && <Notice tone="error">{describeError(error)}</Notice>}
        {data && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-slate-50/70 p-3.5">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <p className="font-semibold text-slate-900 text-sm" data-testid="calendar-provider">
                    {data.provider === "google" ? "Google Calendar" : data.connected ? "Test calendar (development)" : "Google Calendar"}
                    {data.status !== "active" && data.connected && <span className="ml-2 text-rose-700">needs attention</span>}
                  </p>
                  <Pill tone={statusTone}>{statusType}</Pill>
                </div>
                {data.account_email && <p className="text-xs text-slate-500 font-medium">Account: {data.account_email}</p>}
                {data.last_error && <p className="text-xs text-rose-700 font-medium">{data.last_error}</p>}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {data.connected && (
                  <Button variant="secondary" loading={testing} onClick={testConnection}>
                    Test Connection
                  </Button>
                )}
                {canEdit && data.connected && (
                  <>
                    {data.provider === "google" && data.status !== "active" && data.google_configured && (
                      <Button loading={busy} onClick={connectGoogle}>
                        Reconnect
                      </Button>
                    )}
                    <Button variant="secondary" loading={busy} onClick={disconnect}>
                      Disconnect
                    </Button>
                  </>
                )}
              </div>
            </div>

            {!data.connected && (
              <div className="space-y-3">
                <p className="text-sm text-slate-600">
                  No calendar connected. When connected, your AI receptionist automatically checks your live schedule and books appointments without phone tag.
                </p>
                {canEdit && (
                  <div className="flex flex-wrap gap-2">
                    {data.configured_provider === "google" && (
                      <Button loading={busy} disabled={!data.google_configured} onClick={connectGoogle}>
                        Connect Google Calendar
                      </Button>
                    )}
                    {data.mock_available && (
                      <Button variant="secondary" loading={busy} onClick={connectMock}>
                        Connect test calendar
                      </Button>
                    )}
                  </div>
                )}
                {data.configured_provider === "google" && !data.google_configured && (
                  <Notice tone="info">
                    Google Calendar is not configured on the server yet (client ID, secret and encryption key).
                  </Notice>
                )}
              </div>
            )}

            <div className="rounded-xl border border-line bg-white p-3 text-xs text-slate-500 space-y-1">
              <p className="font-medium text-slate-700">Calendar Privacy &amp; Security Guarantee</p>
              <p>Your calendar credentials, tokens, and OAuth secrets remain encrypted on the secure backend. MissedCall AI only requests permission to check busy times and create customer bookings.</p>
            </div>

            {!canEdit && <p className="text-xs text-slate-500">Only owners and admins can change the calendar connection.</p>}
          </>
        )}
      </div>
    </Card>
  );
}

