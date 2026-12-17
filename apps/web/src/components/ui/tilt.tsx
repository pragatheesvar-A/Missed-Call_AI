"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";

/**
 * A card that leans towards the pointer, with a soft light that follows it. Pure decoration:
 *  - only for a real mouse (a touch screen, a pen and keyboard users see the plain card),
 *  - never for anyone who asked their system for reduced motion,
 *  - it changes no layout and no content, so it cannot move a click target away from the pointer,
 *  - one animation frame per pointer event, and the compositor does the rest (transform only).
 */
export function Tilt({
  children,
  className,
  max = 6,
  glare = true,
}: {
  children: ReactNode;
  className?: string;
  /** Largest lean in degrees. */
  max?: number;
  glare?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof window.matchMedia !== "function") return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const fineMouse = window.matchMedia("(hover: hover) and (pointer: fine)");
    if (reduced.matches || !fineMouse.matches) return;

    let frame = 0;
    const reset = () => {
      cancelAnimationFrame(frame);
      el.style.removeProperty("--tilt-x");
      el.style.removeProperty("--tilt-y");
      delete el.dataset.active;
    };
    const onMove = (event: PointerEvent) => {
      if (event.pointerType !== "mouse") return;
      const { clientX, clientY } = event;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = el.getBoundingClientRect();
        if (box.width === 0 || box.height === 0) return;
        const x = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
        const y = Math.min(1, Math.max(0, (clientY - box.top) / box.height));
        el.style.setProperty("--tilt-y", `${((x - 0.5) * 2 * max).toFixed(2)}deg`);
        el.style.setProperty("--tilt-x", `${(-(y - 0.5) * 2 * max).toFixed(2)}deg`);
        el.style.setProperty("--glare-x", `${(x * 100).toFixed(1)}%`);
        el.style.setProperty("--glare-y", `${(y * 100).toFixed(1)}%`);
        el.dataset.active = "true";
      });
    };
    const onPreferenceChange = () => {
      if (reduced.matches) reset();
    };

    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerleave", reset);
    el.addEventListener("pointercancel", reset);
    reduced.addEventListener("change", onPreferenceChange);
    return () => {
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerleave", reset);
      el.removeEventListener("pointercancel", reset);
      reduced.removeEventListener("change", onPreferenceChange);
      cancelAnimationFrame(frame);
    };
  }, [max]);

  return (
    <div ref={ref} className={cx("tilt", className)}>
      {children}
      {glare && <span className="tilt-glare" aria-hidden="true" />}
    </div>
  );
}
