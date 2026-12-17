import { cx } from "@/components/ui/primitives";

/** The MissedCall AI mark: a handset (the call) with a spark (the AI that picks it up). */
export function LogoMark({ className }: { className?: string }) {
  // The gradient is a CSS background, not an SVG <linearGradient>: a gradient id is shared by the whole page, so
  // when the first logo sits in a hidden panel (the auth screens' side panel on phones) every other copy lost it.
  return (
    <svg viewBox="0 0 32 32" className={cx("h-8 w-8 rounded-[28%] bg-gradient-to-br from-indigo-600 to-violet-600", className)} aria-hidden="true">
      <path
        d="M10.5 9.5h3l1.3 3.4-1.7 1.3a9 9 0 0 0 4.6 4.6l1.3-1.7 3.4 1.3v3a1.7 1.7 0 0 1-1.7 1.7A12.3 12.3 0 0 1 8.8 11.2a1.7 1.7 0 0 1 1.7-1.7Z"
        fill="none"
        stroke="#fff"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path d="M22.5 7.5l.7 1.9 1.9.7-1.9.7-.7 1.9-.7-1.9-1.9-.7 1.9-.7.7-1.9Z" fill="#fff" />
    </svg>
  );
}

export function Wordmark({ dark = false, className }: { dark?: boolean; className?: string }) {
  return (
    <span className={cx("text-[15px] font-semibold tracking-tight", dark ? "text-white" : "text-slate-900", className)}>
      MissedCall <span className={dark ? "text-violet-300" : "text-violet-600"}>AI</span>
    </span>
  );
}
