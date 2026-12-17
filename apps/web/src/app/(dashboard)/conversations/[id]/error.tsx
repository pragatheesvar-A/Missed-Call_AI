"use client";

import { ErrorState } from "@/components/ui/primitives";

export default function ConversationError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <div className="p-6"><ErrorState error={error} onRetry={reset} /></div>;
}
