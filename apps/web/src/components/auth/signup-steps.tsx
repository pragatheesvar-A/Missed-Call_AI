import { CheckIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";

export const SIGNUP_STEPS = ["Business", "Account", "Verify email", "AI setup", "Dashboard"] as const;

/** Where the new owner is in the whole journey, from the first form to their dashboard. */
export function SignupSteps({ current }: { current: number }) {
  return (
    <div className="mb-6">
      <p className="mb-2 flex items-center justify-between text-xs font-medium text-slate-500">
        <span>
          Step {current + 1} of {SIGNUP_STEPS.length}: <span className="text-slate-800">{SIGNUP_STEPS[current]}</span>
        </span>
      </p>
      <ol className="flex gap-1.5" aria-label="Sign-up progress">
        {SIGNUP_STEPS.map((label, i) => (
          <li key={label} className="flex-1" aria-current={i === current ? "step" : undefined}>
            <span className="sr-only">
              {label}
              {i < current ? " (done)" : i === current ? " (current)" : ""}
            </span>
            <span
              aria-hidden="true"
              className={cx(
                "relative block h-1.5 overflow-hidden rounded-full transition-colors duration-500",
                i < current ? "bg-emerald-500" : i === current ? "bg-indigo-100" : "bg-slate-200",
              )}
            >
              {i === current && <span className="absolute inset-y-0 left-0 w-1/2 rounded-full bg-indigo-600 animate-step-fill" />}
            </span>
          </li>
        ))}
      </ol>
      <ul className="mt-2 hidden justify-between text-[11px] text-slate-500 sm:flex" aria-hidden="true">
        {SIGNUP_STEPS.map((label, i) => (
          <li key={label} className={cx("flex items-center gap-1", i === current && "font-medium text-indigo-700", i < current && "text-emerald-700")}>
            {i < current && <CheckIcon className="h-3 w-3" />}
            {label}
          </li>
        ))}
      </ul>
    </div>
  );
}
