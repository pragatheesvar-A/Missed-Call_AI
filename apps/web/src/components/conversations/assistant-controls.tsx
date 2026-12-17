"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { Button, Notice } from "@/components/ui/primitives";
import { apiFetch, ApiError, describeError } from "@/lib/api/client";
import type { Conversation } from "@/lib/api/types";
import { devToolsEnabled } from "@/lib/env";

const HANDOFF_LABELS: Record<string, string> = {
  customer_requested_human: "The customer asked for a person",
  customer_upset: "The customer seems upset",
  service_not_offered: "The customer asked for a service you don't list",
  emergency: "Possible emergency",
  emergency_keywords: "Possible emergency",
  electrical_emergency: "Possible electrical emergency",
  turn_limit_reached: "The conversation went on too long for the assistant",
  lead_closed: "The customer wrote after the lead was closed",
};

function reasonLabel(reason: string | null): string {
  if (!reason) return "The assistant asked for a person to take over";
  if (HANDOFF_LABELS[reason]) return HANDOFF_LABELS[reason];
  if (reason.startsWith("assistant_")) return "The assistant hit a problem and stopped";
  return reason;
}

export function useRefresh(conversationId: string) {
  const { mutate } = useSWRConfig();
  return () =>
    mutate(
      (key) =>
        Array.isArray(key) &&
        ["/conversations", "/dashboard/summary", "/leads", `/conversations/${conversationId}`, `/conversations/${conversationId}/messages`].includes(
          key[0] as string,
        ),
    );
}

/** Banner + take over / hand back. The assistant stops replying while a person is in charge. */
export function AssistantBanner({ conversation }: { conversation: Conversation }) {
  const refresh = useRefresh(conversation.id);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(action: "takeover" | "handback") {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/conversations/${conversation.id}/${action}`, { method: "POST" });
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const paused = !conversation.ai_enabled;
  return (
    <div className="space-y-2 border-b border-slate-200 bg-amber-50 px-4 py-2 text-sm" hidden={!paused && !conversation.needs_human}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-amber-900">
          <strong>{conversation.needs_human ? "Needs a person." : "Assistant paused."}</strong>{" "}
          {conversation.needs_human ? reasonLabel(conversation.handoff_reason) : "You are handling this chat."}
        </p>
        <Button variant="secondary" loading={busy} onClick={() => act("handback")} className="py-1">
          Hand back to assistant
        </Button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
    </div>
  );
}

export function TakeOverButton({ conversation }: { conversation: Conversation }) {
  const refresh = useRefresh(conversation.id);
  const [busy, setBusy] = useState(false);
  if (!conversation.ai_enabled) return null;
  return (
    <Button
      variant="ghost"
      loading={busy}
      className="shrink-0 whitespace-nowrap px-2 py-1 text-xs"
      onClick={async () => {
        setBusy(true);
        try {
          await apiFetch(`/conversations/${conversation.id}/takeover`, { method: "POST" });
          await refresh();
        } finally {
          setBusy(false);
        }
      }}
    >
      <span className="hidden sm:inline">Take over conversation</span>
      <span className="sm:hidden">Take over</span>
    </Button>
  );
}

/** Development only: type as the customer to exercise the real assistant (needs ANTHROPIC_API_KEY on the API). */
export function SimulateCustomerReply({ conversationId }: { conversationId: string }) {
  const refresh = useRefresh(conversationId);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!devToolsEnabled) return null;

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/dev/simulate-inbound-message", {
        method: "POST",
        body: { conversation_id: conversationId, text: text.trim() },
      });
      setText("");
      await refresh();
    } catch (err) {
      // The customer's message is saved either way; only the assistant's reply needs the model key.
      setError(
        err instanceof ApiError && err.code === "ai_not_configured"
          ? "Your message was saved, but the assistant can't reply yet: this server has no ANTHROPIC_API_KEY. Add it to apps/api/.env and restart the API."
          : describeError(err),
      );
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={send} className="shrink-0 space-y-2 border-t border-dashed border-indigo-200 bg-indigo-50/50 px-4 py-3">
      <p className="text-xs font-medium text-indigo-700">Dev tool: reply as the customer</p>
      <div className="flex gap-2">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={2000}
          placeholder="Type a customer message…"
          aria-label="Customer message"
          className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
        />
        <Button type="submit" loading={busy} disabled={!text.trim()}>
          Send
        </Button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
    </form>
  );
}
