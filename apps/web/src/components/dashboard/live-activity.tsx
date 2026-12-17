import Link from "next/link";
import { LiveDot } from "@/components/ui/data";
import { cx } from "@/components/ui/primitives";
import { timeAgo } from "@/lib/format";
import type { ActivityEvent } from "@/lib/insights";

const DOT = { brand: "bg-indigo-500", ai: "bg-violet-500", success: "bg-emerald-500", warning: "bg-amber-500" };

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true });

/** A real-time timeline of what MissedCall AI just did. Built only from actual records; refreshes every few seconds. */
export function LiveActivity({ events }: { events: ActivityEvent[] }) {
  if (events.length === 0) {
    return <p className="py-8 text-center text-sm text-slate-500">Activity will appear here as soon as a call is missed.</p>;
  }
  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs text-slate-500">
        <LiveDot tone="success" pulse={false} /> Updating live
      </p>
      <ol className="relative space-y-4 before:absolute before:bottom-1 before:left-[5px] before:top-1 before:w-px before:bg-line">
        {events.map((e, i) => {
          const body = (
            <div className={cx("relative pl-6", i === 0 && "animate-fade-up")}>
              <span className={cx("absolute left-0 top-1.5 h-[11px] w-[11px] rounded-full ring-4 ring-white", DOT[e.tone])} aria-hidden="true" />
              <p className="text-sm text-slate-800">{e.text}</p>
              <p className="tnum text-xs text-slate-500">
                {clock(e.at)} · {timeAgo(e.at)}
              </p>
            </div>
          );
          return (
            <li key={e.id}>
              {e.href ? <Link href={e.href} className="block rounded-md transition hover:opacity-80">{body}</Link> : body}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
