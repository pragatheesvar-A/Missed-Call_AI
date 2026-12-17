import { AiBadge } from "@/components/ui/data";
import { CalendarIcon, CheckIcon, ChatIcon, PhoneMissedIcon, SparkleIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";
import type { FunnelStep } from "@/lib/insights";

const STEPS: { key: FunnelStep["key"]; title: string; note: string; icon: typeof CheckIcon; ai?: boolean }[] = [
  { key: "missed", title: "Missed call", note: "Detected instantly", icon: PhoneMissedIcon },
  { key: "followed_up", title: "AI follow-up", note: "Sent on WhatsApp", icon: SparkleIcon, ai: true },
  { key: "replied", title: "Customer replies", note: "Conversation starts", icon: ChatIcon },
  { key: "qualified", title: "Lead qualified", note: "Details collected", icon: CheckIcon },
  { key: "booked", title: "Appointment", note: "Booked in your calendar", icon: CalendarIcon },
];

/** The product in one picture: what happens to a missed call, with real counts under each stage. */
export function RecoveryFlow({ steps }: { steps: FunnelStep[] }) {
  const count = (k: FunnelStep["key"]) => steps.find((s) => s.key === k)?.count ?? 0;
  const top = Math.max(1, count("missed"));
  return (
    <ol className="grid gap-0 lg:grid-cols-5" aria-label="Lead recovery flow">
      {STEPS.map((step, i) => {
        const n = count(step.key);
        const Icon = step.icon;
        const reached = n > 0;
        const last = i === STEPS.length - 1;
        const nextReached = !last && count(STEPS[i + 1].key) > 0;
        const line = nextReached ? "text-indigo-400" : "text-slate-200";
        return (
          <li key={step.key} className="relative pb-7 pl-16 last:pb-0 lg:px-2 lg:pb-0 lg:pl-2 lg:text-center">
            <span
              className={cx(
                "absolute left-0 top-0 flex h-11 w-11 items-center justify-center rounded-xl ring-1 transition-colors duration-300 lg:relative lg:mx-auto",
                step.ai
                  ? reached ? "bg-violet-600 text-white ring-violet-600" : "bg-violet-50 text-violet-500 ring-violet-100"
                  : reached ? "bg-indigo-600 text-white ring-indigo-600" : "bg-slate-50 text-slate-500 ring-slate-200",
              )}
            >
              <Icon className="h-5 w-5" />
              {reached && i === 0 && <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-emerald-500 ring-2 ring-white" aria-hidden="true" />}
            </span>

            {!last && (
              <>
                {/* vertical connector (phones) */}
                <svg className={cx("absolute left-[21px] top-12 h-[calc(100%-3rem)] w-2 lg:hidden", line)} aria-hidden="true">
                  <line x1="1" y1="0" x2="1" y2="100%" stroke="currentColor" strokeWidth="2" strokeDasharray="4 4" strokeLinecap="round" className={nextReached ? "animate-flow" : undefined} />
                </svg>
                {/* horizontal connector (desktop): from this icon's edge to the next one's */}
                <svg className={cx("absolute left-[calc(50%+34px)] top-[21px] hidden h-2 w-[calc(100%-68px)] lg:block", line)} aria-hidden="true">
                  <line x1="0" y1="1" x2="100%" y2="1" stroke="currentColor" strokeWidth="2" strokeDasharray="4 4" strokeLinecap="round" className={nextReached ? "animate-flow" : undefined} />
                </svg>
              </>
            )}

            <div className="lg:mt-3">
              <p className="text-sm font-medium text-slate-900">
                {step.title} {step.ai && <AiBadge className="ml-1 align-middle" />}
              </p>
              <p className="tnum text-[1.375rem] font-semibold leading-tight tracking-tight text-slate-900">{n}</p>
              <p className="text-xs text-slate-500">{i === 0 ? step.note : `${Math.round((n / top) * 100)}% of missed calls`}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
