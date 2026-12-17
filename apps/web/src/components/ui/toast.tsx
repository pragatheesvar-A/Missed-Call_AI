"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CheckIcon, XIcon, SparkleIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";

type Tone = "success" | "error" | "info" | "ai";
interface ToastItem {
  id: number;
  tone: Tone;
  title: string;
  description?: string;
}
type Notify = (t: { tone?: Tone; title: string; description?: string }) => void;

const ToastContext = createContext<Notify>(() => undefined); // outside a provider (tests): do nothing

export const useToast = (): Notify => useContext(ToastContext);

const TONE: Record<Tone, { ring: string; icon: string; Icon: typeof CheckIcon }> = {
  success: { ring: "ring-emerald-200", icon: "bg-emerald-100 text-emerald-700", Icon: CheckIcon },
  error: { ring: "ring-rose-200", icon: "bg-rose-100 text-rose-700", Icon: XIcon },
  info: { ring: "ring-slate-200", icon: "bg-slate-100 text-slate-700", Icon: CheckIcon },
  ai: { ring: "ring-violet-200", icon: "bg-violet-100 text-violet-700", Icon: SparkleIcon },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setItems((list) => list.filter((t) => t.id !== id)), []);
  const notify = useCallback<Notify>(
    ({ tone = "success", title, description }) => {
      const id = next.current++;
      setItems((list) => [...list.slice(-3), { id, tone, title, description }]);
    },
    [],
  );
  const value = useMemo(() => notify, [notify]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex flex-col items-center gap-2 px-4 md:inset-x-auto md:bottom-6 md:right-6 md:items-end"
      >
        {items.map((t) => (
          <Toast key={t.id} item={t} onDone={() => dismiss(t.id)} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

function Toast({ item, onDone }: { item: ToastItem; onDone: () => void }) {
  useEffect(() => {
    const timer = setTimeout(onDone, item.tone === "error" ? 6000 : 3800);
    return () => clearTimeout(timer);
  }, [item, onDone]);
  const { ring, icon, Icon } = TONE[item.tone];
  return (
    <div
      role={item.tone === "error" ? "alert" : "status"}
      className={cx(
        "pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl bg-white p-3.5 shadow-pop ring-1 animate-toast-in",
        ring,
      )}
    >
      <span className={cx("mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full", icon)}>
        <Icon className="h-3.5 w-3.5" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-slate-900">{item.title}</p>
        {item.description && <p className="mt-0.5 text-xs text-slate-500">{item.description}</p>}
      </div>
      <button type="button" onClick={onDone} aria-label="Dismiss" className="text-slate-500 transition hover:text-slate-700">
        <XIcon className="h-4 w-4" />
      </button>
    </div>
  );
}
