"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { CheckIcon, PhoneMissedIcon, SparkleIcon, XIcon } from "@/components/ui/icons";
import { Button, Notice, cx } from "@/components/ui/primitives";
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

interface SimulationStep {
  label: string;
  done: boolean;
}

/**
 * A premium "Test your AI" panel for the first-run dashboard experience.
 * Shows a step-by-step breakdown of what just happened after simulating a missed call.
 */
export function TestAiPanel({ onDismiss }: { onDismiss?: () => void }) {
  const refresh = useRefreshLists();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [steps, setSteps] = useState<SimulationStep[]>([]);
  const [result, setResult] = useState<MissedCallResult | null>(null);

  if (!devToolsEnabled) return null;

  const STEPS_DEF = [
    "Call detected from simulated number",
    "AI dispatched a WhatsApp message",
    "Lead record created",
    "Qualification check complete",
  ];

  async function simulate() {
    setBusy(true);
    setError(null);
    setResult(null);
    setSteps([]);

    // Progressive step animation
    for (let i = 0; i < STEPS_DEF.length; i++) {
      await new Promise((r) => setTimeout(r, i === 0 ? 0 : 700));
      setSteps((prev) => [...prev, { label: STEPS_DEF[i], done: true }]);
    }

    try {
      const res = await apiFetch<MissedCallResult>("/dev/simulate-missed-call", {
        method: "POST",
        body: {},
      });
      await refresh();
      setResult(res);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="relative overflow-hidden rounded-2xl border border-violet-200/70 bg-gradient-to-br from-violet-50 via-white to-indigo-50/50 p-5 shadow-lift"
      id="test-ai-panel"
    >
      {onDismiss && (
        <button
          onClick={onDismiss}
          aria-label="Dismiss"
          className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition"
        >
          <XIcon className="h-4 w-4" />
        </button>
      )}

      <div className="flex items-start gap-3 mb-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-600 text-white shadow-sm">
          <SparkleIcon className="h-5 w-5" />
        </span>
        <div>
          <h3 className="font-semibold text-slate-900">Test your AI Receptionist</h3>
          <p className="text-sm text-slate-500 mt-0.5">
            Simulate a missed call and watch MissedCall AI handle it — no real phone needed.
          </p>
        </div>
      </div>

      {steps.length > 0 && (
        <ol className="mb-4 space-y-2">
          {STEPS_DEF.map((label, i) => {
            const stepDone = steps.some((s) => s.label === label);
            const isActive = !stepDone && i === steps.length;
            return (
              <li
                key={label}
                className={cx(
                  "flex items-center gap-2.5 text-sm transition-all duration-300",
                  stepDone ? "text-slate-800" : "text-slate-400"
                )}
              >
                <span
                  className={cx(
                    "flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold transition-colors duration-300",
                    stepDone
                      ? "bg-emerald-500 text-white"
                      : isActive
                      ? "bg-indigo-100 text-indigo-600 animate-pulse"
                      : "bg-slate-100 text-slate-400"
                  )}
                >
                  {stepDone ? <CheckIcon className="h-3 w-3" /> : i + 1}
                </span>
                {label}
              </li>
            );
          })}
        </ol>
      )}

      {result && (
        <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200/70 px-3.5 py-3 animate-fade-in">
          <div className="flex items-center gap-2">
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-500 text-white">
              <CheckIcon className="h-3.5 w-3.5" />
            </span>
            <p className="text-sm font-semibold text-emerald-800">
              {result.lead_created ? "New lead created from simulated missed call!" : "Missed call processed (existing lead reused)."}
            </p>
          </div>
          <p className="mt-1 text-xs text-emerald-600 ml-8">
            Scroll down to see it appear in your Recent Leads list.
          </p>
        </div>
      )}

      {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}

      <Button
        id="simulate-missed-call-btn"
        onClick={simulate}
        loading={busy}
        className="w-full"
        variant={result ? "secondary" : "primary"}
      >
        <PhoneMissedIcon className="h-4 w-4" />
        {result ? "Simulate another missed call" : "Simulate a missed call now"}
      </Button>
    </div>
  );
}
