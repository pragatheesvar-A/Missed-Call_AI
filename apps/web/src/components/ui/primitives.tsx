import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";
import { ApiError, describeError } from "@/lib/api/client";

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

/* ------------------------------------------------------------------ form controls */

const control =
  "block rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 " +
  "shadow-[0_1px_2px_rgb(11_16_32/0.06),inset_0_1px_0_rgb(255_255_255/0.9)] " +
  "placeholder:text-slate-400 transition-[border-color,box-shadow] duration-150 " +
  "hover:border-slate-300 hover:shadow-[0_2px_6px_rgb(11_16_32/0.08)] " +
  "focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-500/10 focus:shadow-[0_0_0_4px_rgb(79_70_229/0.1),0_2px_6px_rgb(11_16_32/0.06)] " +
  "disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400";

/** Controls fill their container unless the caller sets a plain width (w-40): the two must not both be applied. */
const fill = (className?: string) => (/(^|\s)w-/.test(className ?? "") ? undefined : "w-full");

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cx(control, fill(props.className), props.className)} />;
}
export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea rows={3} {...props} className={cx(control, fill(props.className), props.className)} />;
}
export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={cx(control, fill(props.className), props.className)} />;
}

/* ------------------------------------------------------------------------ buttons */

type Variant = "primary" | "secondary" | "danger" | "ghost" | "dark";
const variants: Record<Variant, string> = {
  // Raised key: luminous top highlight, indigo bottom lip, layered colour shadow + ambient glow.
  primary:
    "bg-indigo-600 text-white " +
    "shadow-[inset_0_1px_0_rgb(255_255_255/0.24),inset_0_-1px_0_rgb(0_0_0/0.12),0_2px_0_rgb(49_46_129),0_10px_18px_-6px_rgb(79_70_229/0.6),0_2px_4px_rgb(79_70_229/0.2)] " +
    "hover:bg-indigo-500 hover:-translate-y-px " +
    "active:translate-y-0.5 active:bg-indigo-700 active:shadow-[inset_0_1px_0_rgb(255_255_255/0.1),0_0_0_rgb(49_46_129),0_3px_6px_-2px_rgb(79_70_229/0.45)]",
  dark:
    "bg-ink text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.1),0_2px_0_rgb(0_0_0/0.3),0_6px_14px_-6px_rgb(0_0_0/0.4)] " +
    "hover:bg-ink-3 hover:-translate-y-px active:translate-y-0.5 active:bg-ink-2",
  secondary:
    "border border-slate-200 bg-white text-slate-700 " +
    "shadow-[0_1px_2px_rgb(11_16_32/0.06),0_1px_0_rgb(255_255_255/0.9)_inset] " +
    "hover:border-slate-300 hover:bg-slate-50 hover:-translate-y-px hover:shadow-[0_3px_8px_-2px_rgb(11_16_32/0.1)] " +
    "active:translate-y-0 active:bg-slate-100",
  danger:
    "bg-rose-600 text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.2),0_2px_0_rgb(159_18_57),0_8px_14px_-6px_rgb(225_29_72/0.5)] " +
    "hover:bg-rose-500 hover:-translate-y-px active:translate-y-0.5 active:bg-rose-700",
  ghost: "text-slate-600 hover:bg-slate-100 hover:text-slate-800 active:bg-slate-200",
};

export function Button({
  variant = "primary",
  loading = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cx(
        "inline-flex min-h-9 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold tracking-[-0.01em]",
        "transition-[background-color,border-color,box-shadow,transform] duration-150",
        "disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100 disabled:translate-y-0",
        variants[variant],
        className,
      )}
    >
      {loading && <Spinner className="h-4 w-4" />}
      {children}
    </button>
  );
}

/** A link that looks like a button (navigation, not an action). */
export function linkButton(variant: Variant = "secondary", className?: string): string {
  return cx(
    "inline-flex min-h-9 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold tracking-[-0.01em]",
    "transition-[background-color,border-color,box-shadow,transform] duration-150",
    variants[variant],
    className,
  );
}

export function Field({
  label,
  htmlFor,
  hint,
  error,
  children,
}: {
  label: string;
  htmlFor?: string;
  hint?: string;
  error?: string | null;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1.5 block text-sm font-medium text-slate-800">
        {label}
      </label>
      {children}
      {error ? (
        <p className="mt-1.5 text-xs text-rose-600" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="mt-1.5 text-xs text-slate-500">{hint}</p>
      ) : null}
    </div>
  );
}

/* --------------------------------------------------------------------- containers */

export function Card({
  title,
  description,
  actions,
  children,
  className,
  interactive = false,
  fill = false,
}: {
  title?: ReactNode;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  interactive?: boolean;
  /** Stretch the body to the card's height so a footer can sit at the bottom (equal-height cards in a row). */
  fill?: boolean;
}) {
  return (
    <section
      className={cx(
        "rounded-2xl border border-line bg-white",
        "shadow-[0_1px_3px_rgb(11_16_32/0.06),0_1px_2px_rgb(11_16_32/0.04)]",
        "ring-1 ring-black/[0.025]",
        interactive && "transition-[box-shadow,transform,border-color] duration-200 hover:-translate-y-0.5 hover:border-slate-200 hover:shadow-[0_4px_12px_-2px_rgb(11_16_32/0.1),0_2px_4px_rgb(11_16_32/0.05)]",
        fill && "flex flex-col",
        className,
      )}
    >
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line/70 bg-slate-50/60 px-4 py-3.5 sm:px-5 rounded-t-2xl">
          <div className="min-w-0">
            {title && <h2 className="text-[0.8125rem] font-semibold tracking-[-0.01em] text-slate-800">{title}</h2>}
            {description && <p className="mt-0.5 text-xs text-slate-500 leading-relaxed">{description}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={cx("px-4 py-4 sm:px-5", fill && "flex flex-1 flex-col")}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  eyebrow?: string;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && (
          <p className="mb-1.5 text-[10.5px] font-bold uppercase tracking-[0.1em] text-indigo-500">{eyebrow}</p>
        )}
        <h1
          className="text-[1.65rem] font-bold leading-[1.2] tracking-[-0.035em] text-slate-900 sm:text-[1.9rem]"
          style={{ fontFamily: "var(--font-display)" }}
        >
          {title}
        </h1>
        {description && <div className="mt-1.5 text-sm leading-relaxed text-slate-500">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/* ------------------------------------------------------------ loading / empty / error */

export function Spinner({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg className={cx("animate-spin text-current", className)} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" className="opacity-25" />
      <path d="M4 12a8 8 0 018-8" stroke="currentColor" strokeWidth="4" strokeLinecap="round" className="opacity-75" />
    </svg>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className)} aria-hidden="true" />;
}

/** Placeholder rows while data loads: content-shaped, so the page does not jump when it arrives. */
export function LoadingBlock({ label = "Loading…", rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-label={label} className="space-y-3 py-4">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3">
          <Skeleton className="h-9 w-9 shrink-0 rounded-full" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3.5 w-1/3" />
            <Skeleton className="h-3 w-3/4" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-14 text-center animate-fade-up">
      {icon && (
        <div className="mb-2 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
          {icon}
        </div>
      )}
      <p className="text-base font-semibold tracking-tight text-slate-900">{title}</p>
      {description && <p className="max-w-sm text-sm leading-relaxed text-slate-500">{description}</p>}
      {action && <div className="mt-3 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL;

/**
 * Friendly failure state. Server faults never show their technical message; a 4xx carries text the API wrote
 * for the user (for example "Only owners can do this"), which is safe and useful to show.
 */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const offline = error instanceof ApiError && error.status === 0;
  const userFacing = error instanceof ApiError && error.status >= 400 && error.status < 500;
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-12 text-center" role="alert">
      <div className="mb-1 flex h-11 w-11 items-center justify-center rounded-2xl bg-rose-50 text-rose-600 ring-1 ring-rose-100">
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
          <path d="M12 8v5m0 3.5h.01M10.3 4.2 2.9 17a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0Z" />
        </svg>
      </div>
      <p className="text-base font-semibold tracking-tight text-slate-900">
        {offline ? "Can't reach the server" : "Something went wrong"}
      </p>
      <p className="max-w-md text-sm text-slate-500">
        {offline
          ? "Check your internet connection. Your customer data is safe."
          : userFacing
            ? describeError(error)
            : "Your customer data is safe. Please try again."}
      </p>
      <div className="mt-2 flex flex-wrap justify-center gap-2">
        {onRetry && (
          <Button variant="secondary" onClick={onRetry}>
            Retry
          </Button>
        )}
        {SUPPORT_EMAIL && (
          <a href={`mailto:${SUPPORT_EMAIL}`} className={linkButton("ghost")}>
            Contact support
          </a>
        )}
      </div>
    </div>
  );
}

export function Notice({
  tone,
  children,
}: {
  tone: "success" | "error" | "info";
  children: ReactNode;
}) {
  const tones = {
    success: "border-emerald-200/70 bg-emerald-50/80 text-emerald-900 shadow-[inset_0_1px_0_rgb(255_255_255/0.7)]",
    error: "border-rose-200/70 bg-rose-50/80 text-rose-900 shadow-[inset_0_1px_0_rgb(255_255_255/0.7)]",
    info: "border-sky-200/70 bg-sky-50/80 text-sky-900 shadow-[inset_0_1px_0_rgb(255_255_255/0.7)]",
  };
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cx("rounded-xl border px-4 py-3 text-sm animate-fade-in", tones[tone])}
    >
      {children}
    </div>
  );
}
