"use client";

import { useState, type FormEvent } from "react";
import { useRefresh } from "@/components/conversations/assistant-controls";
import { SparkleIcon } from "@/components/ui/icons";
import { Button, Notice, Textarea } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { apiFetch, describeError } from "@/lib/api/client";
import type { Conversation, ReplyDraft } from "@/lib/api/types";

export const MAX_REPLY_CHARS = 1000;

/**
 * A person answers the customer. "Suggest a reply" asks the assistant for a starting point; it is put in
 * the box for the owner to read and edit and is only sent when they press Send.
 */
export function ReplyComposer({ conversation }: { conversation: Conversation }) {
  const refresh = useRefresh(conversation.id);
  const toast = useToast();
  const [text, setText] = useState("");
  const [drafted, setDrafted] = useState(false);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function suggest() {
    if (text.trim() && !confirmOverwrite) { setConfirmOverwrite(true); return; }
    setConfirmOverwrite(false);
    setSuggesting(true);
    setError(null);
    try {
      const result = await apiFetch<ReplyDraft>(`/conversations/${conversation.id}/suggest-reply`, { method: "POST" });
      setText(result.draft);
      setDrafted(true);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSuggesting(false);
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const body = text.trim();
    if (!body) return;
    setSending(true);
    setError(null);
    try {
      await apiFetch(`/conversations/${conversation.id}/reply`, { method: "POST", body: { body } });
      setText("");
      setDrafted(false);
      toast({ title: "Reply queued", description: "It is sent to the customer as soon as WhatsApp accepts it.", tone: "success" });
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <form onSubmit={send} className="shrink-0 space-y-2 border-t border-line bg-white px-4 py-3" aria-label="Reply to the customer">
      {error && <Notice tone="error">{error}</Notice>}
      <label htmlFor="reply-text" className="sr-only">
        Your reply
      </label>
      <Textarea
        id="reply-text"
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={MAX_REPLY_CHARS}
        rows={2}
        placeholder="Write a reply to the customer…"
        disabled={sending}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className={drafted ? "text-xs font-medium text-violet-700" : "text-xs text-slate-500"} aria-live="polite">
          {drafted
            ? "Draft from the assistant. Read and edit it: nothing has been sent yet."
            : conversation.ai_enabled
              ? "Sending a reply takes over this chat: the assistant stops replying until you hand it back."
              : `${text.length}/${MAX_REPLY_CHARS}`}
        </p>
        <div className="flex items-center gap-2">
          {confirmOverwrite ? (
            <>
              <p className="text-xs text-amber-700">Replace your draft?</p>
              <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={suggest}>Yes, replace</Button>
              <Button type="button" variant="ghost" className="px-2 py-1 text-xs" onClick={() => setConfirmOverwrite(false)}>Cancel</Button>
            </>
          ) : (
            <Button type="button" variant="secondary" loading={suggesting} disabled={sending} onClick={suggest}>
              <SparkleIcon className="h-4 w-4 text-violet-600" /> Suggest a reply
            </Button>
          )}
          <Button type="submit" loading={sending} disabled={!text.trim() || suggesting}>
            Send
          </Button>
        </div>
      </div>
    </form>
  );
}
