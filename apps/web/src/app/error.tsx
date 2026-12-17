"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/primitives";

/** Shown when a page crashes while rendering. Never shows the error text: it may contain internals. */
export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // The digest lets you find the matching server log line; the message stays out of the UI.
    console.error("page_error", error.digest ?? "no-digest");
  }, [error]);

  return (
    <main className="flex min-h-dvh items-center justify-center px-4">
      <div role="alert" className="w-full max-w-md rounded-xl border border-rose-200 bg-white p-6 text-center shadow-sm">
        <h1 className="text-lg font-semibold text-slate-900">Something went wrong</h1>
        <p className="mt-2 text-sm text-slate-600">
          We couldn&apos;t show this page. Your data is safe. Please try again, and contact support if it keeps happening.
        </p>
        {error.digest && <p className="mt-2 text-xs text-slate-500">Reference: {error.digest}</p>}
        <div className="mt-4 flex justify-center gap-2">
          <Button onClick={() => reset()}>Try again</Button>
          <a
            href="/dashboard"
            className="inline-flex items-center rounded-lg border border-slate-300 px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Go to dashboard
          </a>
        </div>
      </div>
    </main>
  );
}
