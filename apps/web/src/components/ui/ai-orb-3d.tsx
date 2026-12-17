"use client";

import { useEffect, useRef, useState } from "react";
import { cx } from "@/components/ui/primitives";

interface AiOrb3dProps {
  size?: number;
  className?: string;
  active?: boolean;
}

export function AiOrb3d({ size = 180, className, active = true }: AiOrb3dProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  // Initialize from the actual media query / window state so the first render is already correct,
  // avoiding a synchronous setState inside an effect (which would cause a cascade re-render).
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );
  const [isMobile] = useState(() =>
    typeof window !== "undefined"
      ? window.innerWidth < 768 || "ontouchstart" in window
      : false,
  );

  useEffect(() => {
    const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const handleMotionChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    motionQuery.addEventListener("change", handleMotionChange);
    return () => motionQuery.removeEventListener("change", handleMotionChange);
  }, []);

  useEffect(() => {
    if (reducedMotion || isMobile || !active || !canvasRef.current) return;

    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let animId: number;
    let angle = 0;

    const render = () => {
      ctx.clearRect(0, 0, size, size);
      const cx = size / 2;
      const cy = size / 2;
      const radius = size * 0.35;

      angle += 0.015;

      // Outer ambient glowing aura
      const auraGrad = ctx.createRadialGradient(cx, cy, radius * 0.2, cx, cy, radius * 1.3);
      auraGrad.addColorStop(0, "rgba(124, 58, 237, 0.45)");
      auraGrad.addColorStop(0.5, "rgba(99, 102, 241, 0.25)");
      auraGrad.addColorStop(1, "rgba(124, 58, 237, 0)");

      ctx.fillStyle = auraGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, radius * 1.3, 0, Math.PI * 2);
      ctx.fill();

      // Core 3D Sphere gradient with dynamic lighting shift
      const lightX = cx + Math.cos(angle) * (radius * 0.4);
      const lightY = cy + Math.sin(angle) * (radius * 0.4);

      const sphereGrad = ctx.createRadialGradient(lightX, lightY, radius * 0.05, cx, cy, radius);
      sphereGrad.addColorStop(0, "#c084fc");
      sphereGrad.addColorStop(0.4, "#7c3aed");
      sphereGrad.addColorStop(0.8, "#4f46e5");
      sphereGrad.addColorStop(1, "#1e1b4b");

      ctx.fillStyle = sphereGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.fill();

      // Orbiting energy nodes
      for (let i = 0; i < 4; i++) {
        const orbitAngle = angle * (i % 2 === 0 ? 1 : -1) + (i * Math.PI) / 2;
        const ox = cx + Math.cos(orbitAngle) * (radius * 0.85);
        const oy = cy + Math.sin(orbitAngle * 1.2) * (radius * 0.6);

        ctx.fillStyle = i % 2 === 0 ? "rgba(255, 255, 255, 0.95)" : "rgba(167, 139, 250, 0.9)";
        ctx.beginPath();
        ctx.arc(ox, oy, 3.5 + Math.sin(angle + i) * 1.5, 0, Math.PI * 2);
        ctx.fill();
      }

      animId = requestAnimationFrame(render);
    };

    render();

    return () => {
      cancelAnimationFrame(animId);
    };
  }, [reducedMotion, isMobile, active, size]);

  // Fallback for Mobile or Reduced Motion users: Static, crisp SVG gradient sphere
  if (reducedMotion || isMobile) {
    return (
      <div
        className={cx("relative flex items-center justify-center shrink-0", className)}
        style={{ width: size, height: size }}
        aria-hidden="true"
      >
        <svg viewBox="0 0 100 100" className="w-full h-full drop-shadow-xl">
          <defs>
            <radialGradient id="static-orb-grad" cx="35%" cy="35%" r="65%">
              <stop offset="0%" stopColor="#c084fc" />
              <stop offset="45%" stopColor="#7c3aed" />
              <stop offset="85%" stopColor="#4f46e5" />
              <stop offset="100%" stopColor="#1e1b4b" />
            </radialGradient>
          </defs>
          <circle cx="50" cy="50" r="42" fill="url(#static-orb-grad)" />
          <circle cx="50" cy="50" r="46" stroke="rgba(167,139,250,0.3)" strokeWidth="1.5" fill="none" />
        </svg>
      </div>
    );
  }

  return (
    <div className={cx("relative flex items-center justify-center shrink-0", className)}>
      <canvas
        ref={canvasRef}
        width={size}
        height={size}
        className="block drop-shadow-2xl"
        aria-hidden="true"
      />
    </div>
  );
}
