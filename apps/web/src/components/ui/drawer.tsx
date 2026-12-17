"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { XIcon } from "@/components/ui/icons";
import { cx } from "@/components/ui/primitives";

/**
 * Side panel on desktop, full-screen sheet on phones. Built on the native <dialog>, so the browser provides
 * the focus trap, Escape to close and inert background: nothing to get subtly wrong.
 */
export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = "md:max-w-xl",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", ""); // very old browsers / test DOMs
      panel.current?.focus({ preventScroll: true }); // start inside the panel, not on the close button
    } else if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);

  if (!open) return <dialog ref={ref} className="sheet" aria-hidden="true" />;

  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-labelledby="drawer-title"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose(); // click on the backdrop
      }}
    >
      <div className="flex h-full w-full justify-end">
        <div
          ref={panel}
          tabIndex={-1}
          className={cx(
            "flex h-full w-full flex-col bg-white shadow-pop outline-none focus:outline-none focus-visible:outline-none md:rounded-l-2xl",
            "animate-sheet-up md:animate-slide-in",
            width,
          )}
        >
          <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
            <div className="min-w-0">
              <h2 id="drawer-title" className="truncate text-base font-semibold tracking-tight text-slate-900">
                {title}
              </h2>
              {subtitle && <div className="mt-0.5 text-sm text-slate-500">{subtitle}</div>}
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="-mr-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
            >
              <XIcon />
            </button>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">{children}</div>
          {footer && <footer className="border-t border-line bg-slate-50/60 px-5 py-3.5">{footer}</footer>}
        </div>
      </div>
    </dialog>
  );
}
