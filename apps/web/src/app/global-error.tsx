"use client";

import "./globals.css";

/** Last resort: the root layout itself failed, so this must render its own <html>. */
export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <main className="flex min-h-dvh items-center justify-center px-4">
          <div role="alert" className="w-full max-w-md rounded-xl border border-rose-200 bg-white p-6 text-center shadow-sm">
            <h1 className="text-lg font-semibold text-slate-900">MissedCall AI is having trouble</h1>
            <p className="mt-2 text-sm text-slate-600">Please reload the page. If this keeps happening, contact support.</p>
            <button
              type="button"
              onClick={() => reset()}
              className="mt-4 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              Reload
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}
