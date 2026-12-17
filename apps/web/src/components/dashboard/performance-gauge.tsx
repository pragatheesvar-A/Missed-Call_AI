"use client";

import { cx } from "@/components/ui/primitives";

interface PerformanceGaugeProps {
  /** Value 0–100 */
  value: number | null;
  label: string;
  description: string;
  className?: string;
}

/** Arc colour based on the score. */
function gaugeColor(v: number): { stroke: string; glow: string; label: string } {
  if (v >= 80) return { stroke: "#059669", glow: "rgb(5 150 105 / 0.25)", label: "Excellent" };
  if (v >= 60) return { stroke: "#4f46e5", glow: "rgb(79 70 229 / 0.2)", label: "Good" };
  if (v >= 40) return { stroke: "#f59e0b", glow: "rgb(245 158 11 / 0.2)", label: "Fair" };
  return { stroke: "#e11d48", glow: "rgb(225 29 72 / 0.2)", label: "Needs work" };
}

/**
 * A semicircular gauge for AI performance scores. SVG-based, no dependencies.
 * Shows a half-circle arc that fills proportionally to the score, with a glow effect
 * and a label beneath. Renders a "—" state when the value is null.
 */
export function PerformanceGauge({ value, label, description, className }: PerformanceGaugeProps) {
  const v = value ?? 0;
  const color = gaugeColor(v);
  const SIZE = 120;
  const SW = 10;
  const R = (SIZE - SW) / 2;
  const C = Math.PI * R; // semicircle circumference
  const dashOffset = C * (1 - v / 100);

  return (
    <div className={cx("flex flex-col items-center", className)} data-testid={`gauge-${label.toLowerCase().replace(/\s+/g, "-")}`}>
      <div className="relative" style={{ width: SIZE, height: SIZE / 2 + 10 }}>
        <svg width={SIZE} height={SIZE / 2 + SW} viewBox={`0 0 ${SIZE} ${SIZE / 2 + SW}`} aria-hidden="true">
          {/* track */}
          <path
            d={`M ${SW / 2},${SIZE / 2} A ${R},${R} 0 0 1 ${SIZE - SW / 2},${SIZE / 2}`}
            fill="none"
            stroke="#e8ecf3"
            strokeWidth={SW}
            strokeLinecap="round"
          />
          {/* fill */}
          {value !== null && (
            <path
              d={`M ${SW / 2},${SIZE / 2} A ${R},${R} 0 0 1 ${SIZE - SW / 2},${SIZE / 2}`}
              fill="none"
              stroke={color.stroke}
              strokeWidth={SW}
              strokeLinecap="round"
              strokeDasharray={C}
              strokeDashoffset={dashOffset}
              style={{
                transition: "stroke-dashoffset 900ms cubic-bezier(0.2,0.7,0.2,1)",
                filter: `drop-shadow(0 0 6px ${color.glow})`,
              }}
            />
          )}
        </svg>
        {/* Center number */}
        <span className={cx("tnum absolute inset-x-0 bottom-0 text-center text-2xl font-bold", value === null ? "text-slate-400" : "text-slate-900")}>
          {value === null ? "—" : `${v}%`}
        </span>
      </div>
      <p className="mt-1 text-xs font-semibold text-slate-700">{label}</p>
      <p className="text-[10px] text-slate-500">{value === null ? description : color.label}</p>
    </div>
  );
}
