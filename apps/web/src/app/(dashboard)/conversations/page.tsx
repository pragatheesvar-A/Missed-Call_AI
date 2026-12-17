import { AiBadge } from "@/components/ui/data";
import { ChatIcon } from "@/components/ui/icons";

export default function ConversationsIndexPage() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
        <ChatIcon className="h-6 w-6" />
      </span>
      <p className="text-base font-semibold tracking-tight text-slate-900">Select a conversation</p>
      <p className="max-w-xs text-sm text-slate-500">
        Read the chat, see what the assistant collected, and take over any time. <AiBadge label="AI" className="ml-1 align-middle" /> marks what the assistant wrote.
      </p>
    </div>
  );
}
