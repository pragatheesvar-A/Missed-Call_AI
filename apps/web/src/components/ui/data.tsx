import type { ReactNode } from "react";
import { SparkleIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";
import { Tilt } from "@/components/ui/tilt";

/* ---------------------------------------------------------------------------- pills */

export type Tone = "neutral" | "brand" | "ai" | "success" | "warning" | "danger" | "info";

const PILL: Record<Tone, { box: string; dot: string }> = {
  neutral: { box: "bg-slate-100 text-slate-700 ring-slate-200", dot: "bg-slate-400" },
  brand: { box: "bg-indigo-50 text-indigo-700 ring-indigo-100", dot: "bg-indigo-500" },
  ai: { box: "bg-violet-50 text-violet-700 ring-violet-100", dot: "bg-violet-500" },
  success: { box: "bg-emerald-50 text-emerald-700 ring-emerald-100", dot: "bg-emerald-500" },
  warning: { box: "bg-amber-50 text-amber-800 ring-amber-100", dot: "bg-amber-500" },
  danger: { box: "bg-rose-50 text-rose-700 ring-rose-100", dot: "bg-rose-500" },
  info: { box: "bg-sky-50 text-sky-700 ring-sky-100", dot: "bg-sky-500" },
};

/** A status label. It always carries text (and a dot), so meaning never depends on colour alone. */
export function Pill({ tone = "neutral", children, dot = true, className }: { tone?: Tone; children: ReactNode; dot?: boolean; className?: string }) {
  const t = PILL[tone];
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", t.box, className)}>
      {dot && <span className={cx("h-1.5 w-1.5 rounded-full", t.dot)} aria-hidden="true" />}
      {children}
    </span>
  );
}

/** A small live dot, e.g. "AI handling". `pulse` shows it is happening right now. */
export function LiveDot({ tone = "ai", pulse = false }: { tone?: "ai" | "success" | "warning" | "neutral"; pulse?: boolean }) {
  const color = { ai: "bg-violet-500", success: "bg-emerald-500", warning: "bg-amber-500", neutral: "bg-slate-400" }[tone];
  return <span className={cx("inline-block h-2 w-2 rounded-full", color, pulse && tone === "ai" && "animate-pulse-ring")} aria-hidden="true" />;
}

/* -------------------------------------------------------------------------- AI marks */

/** Marks anything the AI did, in the AI accent colour, so AI and human are never confused. */
export function AiBadge({ label = "AI", className }: { label?: string; className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-md bg-violet-50 px-1.5 py-0.5 text-[11px] font-semibold text-violet-700 ring-1 ring-inset ring-violet-100", className)}>
      <SparkleIcon className="h-3 w-3" />
      {label}
    </span>
  );
}

export function TypingDots({ label = "AI is preparing a response…" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-xs text-violet-700" role="status">
      <span className="inline-flex gap-1" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <span key={i} className="h-1.5 w-1.5 rounded-full bg-violet-500 animate-typing" style={{ animationDelay: `${i * 150}ms` }} />
        ))}
      </span>
      {label}
    </span>
  );
}

/* ------------------------------------------------------------------------- avatars */

const AVATAR_TONES = [
  "bg-indigo-100 text-indigo-700",
  "bg-sky-100 text-sky-700",
  "bg-emerald-100 text-emerald-700",
  "bg-amber-100 text-amber-800",
  "bg-rose-100 text-rose-700",
  "bg-teal-100 text-teal-700",
];

export function initials(name: string): string {
  if (!/\p{L}/u.test(name)) return name.trim() ? "#" : "?"; // a bare phone number has no initials
  const parts = name.replace(/[^\p{L}\p{N}\s]/gu, " ").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function Avatar({ name, size = "md", ai = false }: { name: string; size?: "sm" | "md" | "lg"; ai?: boolean }) {
  const sizes = { sm: "h-7 w-7 text-[11px]", md: "h-9 w-9 text-xs", lg: "h-12 w-12 text-sm" };
  if (ai) {
    return (
      <span className={cx("flex shrink-0 items-center justify-center rounded-full bg-violet-100 text-violet-700", sizes[size])} aria-hidden="true">
        <SparkleIcon className="h-1/2 w-1/2" />
      </span>
    );
  }
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return (
    <span className={cx("flex shrink-0 items-center justify-center rounded-full font-semibold", AVATAR_TONES[Math.abs(hash) % AVATAR_TONES.length], sizes[size])} aria-hidden="true">
      {initials(name)}
    </span>
  );
}

/* ---------------------------------------------------------------------- lead score */

export function scoreTone(score: number | null | undefined): { stroke: string; text: string; label: string } {
  const s = score ?? 0;
  if (s >= 70) return { stroke: "#16a34a", text: "text-emerald-700", label: "Strong" };
  if (s >= 40) return { stroke: "#f59e0b", text: "text-amber-700", label: "Warm" };
  return { stroke: "#94a3b8", text: "text-slate-600", label: "Early" };
}

/** Circular lead score. The number is always printed, so the ring is decoration, not the only signal. */
export function ScoreRing({ score, size = 56 }: { score: number | null | undefined; size?: number }) {
  const value = Math.max(0, Math.min(100, score ?? 0));
  const r = (size - 8) / 2;
  const c = 2 * Math.PI * r;
  const tone = scoreTone(value);
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} role="img" aria-label={`Lead score ${value} out of 100`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" aria-hidden="true">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#e8ecf3" strokeWidth="5" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={tone.stroke}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - value / 100)}
          style={{ transition: "stroke-dashoffset 700ms cubic-bezier(0.2,0.7,0.2,1)" }}
        />
      </svg>
      <span className={cx("tnum absolute inset-0 flex items-center justify-center text-sm font-semibold", tone.text)}>{value}</span>
    </div>
  );
}

/* ------------------------------------------------------------------------ KPI card */

export function KpiCard({
  label,
  value,
  hint,
  icon,
  tone = "brand",
  testId,
  className,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon: ReactNode;
  tone?: "brand" | "ai" | "success" | "warning";
  testId?: string;
  className?: string;
}) {
  const tones = {
    brand: "bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100",
    ai: "bg-violet-50 text-violet-600 ring-1 ring-violet-100",
    success: "bg-emerald-50 text-emerald-600 ring-1 ring-emerald-100",
    warning: "bg-amber-50 text-amber-600 ring-1 ring-amber-100",
  };
  const topAccent = {
    brand: "before:bg-indigo-500",
    ai: "before:bg-violet-500",
    success: "before:bg-emerald-500",
    warning: "before:bg-amber-500",
  };
  return (
    <Tilt max={4} className={className}>
      <div className={cx("depth relative h-full rounded-xl border border-line bg-white p-4 overflow-hidden before:absolute before:inset-x-0 before:top-0 before:h-0.5", topAccent[tone])}>
        <div className="flex items-center justify-between">
          <p className="text-[13px] font-medium text-slate-500">{label}</p>
          <span className={cx("flex h-8 w-8 items-center justify-center rounded-lg shadow-sm", tones[tone])}>{icon}</span>
        </div>
        <p className="tnum mt-2.5 text-[1.75rem] font-bold leading-none tracking-tight text-slate-900" data-testid={testId}>
          {value}
        </p>
        {hint && <p className="mt-2 text-xs font-medium text-slate-500">{hint}</p>}
      </div>
    </Tilt>
  );
}


/* ------------------------------------------------------------------ segmented tabs */

export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string; count?: number }[];
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex max-w-full gap-0.5 overflow-x-auto rounded-lg bg-slate-100 p-0.5">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(o.value)}
            className={cx(
              "flex min-h-8 items-center gap-1.5 whitespace-nowrap rounded-md px-3 text-sm font-medium transition-[background-color,color,box-shadow] duration-150",
              active ? "bg-white text-slate-900 shadow-card" : "text-slate-600 hover:text-slate-900",
            )}
          >
            {o.label}
            {o.count !== undefined && <span className="tnum text-xs text-slate-600">{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
