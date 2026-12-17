"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { apiFetch, describeError } from "@/lib/api/client";
import type { Message } from "@/lib/api/types";

/** Plain-language delivery state of one outbound message. "Sent" means WhatsApp accepted it. */
export const DELIVERY_LABEL: Record<string, string> = {
  queued: "Sending…",
  sent: "Sent",
  delivered: "Delivered",
  read: "Read",
  failed: "Not delivered",
};

/** ``onDark``: the bubble is the owner's indigo one; every other bubble is light, so the text needs dark colours. */
export function DeliveryStatus({ message, onDark = false }: { message: Message; onDark?: boolean }) {
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (message.direction !== "outbound") return null;

  async function retry() {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/messages/${message.id}/retry`, { method: "POST" });
      await mutate((key) => Array.isArray(key) && String(key[0]).endsWith("/messages"));
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const failed = message.status === "failed";
  return (
    <span className="mt-0.5 block text-[11px]" data-testid="delivery-status">
      <span className={failed ? (onDark ? "font-medium text-amber-200" : "font-medium text-amber-800") : onDark ? "text-indigo-100" : "text-slate-600"}>
        {DELIVERY_LABEL[message.status] ?? message.status}
      </span>
      {failed && (
        <>
          {message.error_message && <span className={onDark ? "block text-indigo-100" : "block text-slate-700"}>{message.error_message}</span>}
          <button
            type="button"
            onClick={retry}
            disabled={busy}
            className={onDark ? "mt-0.5 rounded bg-white/15 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-white/25 disabled:opacity-60" : "mt-0.5 rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-800 ring-1 ring-slate-300 hover:bg-slate-200 disabled:opacity-60"}
          >
            {busy ? "Retrying…" : "Retry"}
          </button>
          {error && <span className={onDark ? "block text-amber-200" : "block text-rose-700"}>{error}</span>}
        </>
      )}
    </span>
  );
}
