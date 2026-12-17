"use client";

import { useMemo } from "react";
import { Tilt } from "@/components/ui/tilt";
import { Card } from "@/components/ui/primitives";
import { useLiveEvents, useLiveStatus } from "@/hooks/use-realtime";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { useBusinessSummary } from "@/lib/api/hooks";

/** Which node a live change lights up. Only real events from the live stream ever move anything. */
const NODE_FOR_TABLE: Record<string, string> = {
  calls: "missed",
  leads: "missed",
  conversations: "followed",
  messages: "replied",
  appointments: "booked",
};

interface NodeSpec {
  id: string;
  label: string;
  value: number;
  angle: number; // degrees, 0 = right
  tone: string;
}

const CX = 200;
const CY = 130;
const RX = 145;
const RY = 88;

export function nodeRadius(value: number, max: number): number {
  if (max <= 0) return 13;
  return 13 + Math.round(15 * Math.sqrt(Math.max(0, value) / max));
}

/**
 * The live picture of the business: the assistant in the middle and what it is doing around it. Every number is a
 * real count from the last 7 days (the same measured numbers as the insight card); node size follows the count; a
 * pulse travels along a line only when a real change arrives on the live stream. Plain SVG (no WebGL, nothing to
 * download, no render loop): with reduced motion it is a still picture.
 */
export function BusinessCore() {
  const { data } = useBusinessSummary(7);
  const live = useLiveStatus();
  const events = useLiveEvents();
  const reduced = useReducedMotion();
  const m = data?.measured;

  const nodes: NodeSpec[] = useMemo(
    () => [
      { id: "missed", label: "Missed calls", value: m?.missed_calls ?? 0, angle: 200, tone: "#f59e0b" },
      { id: "followed", label: "Followed up", value: m?.followed_up ?? 0, angle: 270, tone: "#7c3aed" },
      { id: "replied", label: "Replied", value: m?.replied ?? 0, angle: 340, tone: "#4f46e5" },
      { id: "qualified", label: "Qualified", value: m?.qualified ?? 0, angle: 20, tone: "#059669" },
      { id: "booked", label: "Appointments", value: m?.appointments ?? 0, angle: 90, tone: "#0ea5e9" },
      { id: "hot", label: "Hot, unbooked", value: m?.open_hot_without_appointment ?? 0, angle: 160, tone: "#e11d48" },
    ],
    [m],
  );
  const max = Math.max(1, ...nodes.map((n) => n.value));

  // The latest live event per node (read straight from the live stream, so a new event restarts that pulse).
  const pulses = useMemo(() => {
    const latest: Record<string, number> = {};
    for (const event of [...events].reverse()) {
      const node = NODE_FOR_TABLE[event.table];
      if (node) latest[node] = event.at;
    }
    return latest;
  }, [events]);

  const place = (angle: number) => ({
    x: CX + RX * Math.cos((angle * Math.PI) / 180),
    y: CY + RY * Math.sin((angle * Math.PI) / 180),
  });
  const summary = nodes.map((n) => `${n.label}: ${n.value}`).join(", ");

  return (
    <Card
      title="AI business core"
      description="Live activity from the last 7 days. Node size follows the real count."
      actions={
        <span className="inline-flex items-center gap-1.5 text-xs text-slate-500" data-testid="core-live">
          <span className={live === "live" ? "h-2 w-2 rounded-full bg-emerald-500" : "h-2 w-2 rounded-full bg-slate-300"} aria-hidden="true" />
          {live === "live" ? "Live" : "Not live"}
        </span>
      }
    >
      <Tilt max={3} glare={false} className="mx-auto max-w-xl">
        <svg viewBox="0 0 400 260" className="h-auto w-full" role="img" aria-label={`Business activity, last 7 days. ${summary}.`} data-testid="core-svg">
          <defs>
            <radialGradient id="core-glow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#8b5cf6" stopOpacity="0.9" />
              <stop offset="100%" stopColor="#4f46e5" stopOpacity="0.85" />
            </radialGradient>
            <filter id="core-shadow" x="-30%" y="-30%" width="160%" height="160%">
              <feDropShadow dx="0" dy="6" stdDeviation="5" floodColor="#4f46e5" floodOpacity="0.28" />
            </filter>
          </defs>
          <ellipse cx={CX} cy={CY} rx={RX + 10} ry={RY + 10} fill="none" stroke="#e6eaf2" strokeDasharray="2 6" />
          {nodes.map((n) => {
            const p = place(n.angle);
            return (
              <g key={n.id}>
                <line x1={CX} y1={CY} x2={p.x} y2={p.y} stroke={n.tone} strokeOpacity="0.35" strokeWidth="1.5" />
                {!reduced && pulses[n.id] !== undefined && (
                  <circle key={pulses[n.id]} r="4" fill={n.tone} data-testid={`pulse-${n.id}`}>
                    <animateMotion dur="1.1s" repeatCount="1" path={`M${CX},${CY} L${p.x},${p.y}`} />
                  </circle>
                )}
              </g>
            );
          })}
          <circle cx={CX} cy={CY} r="26" fill="url(#core-glow)" filter="url(#core-shadow)" />
          <text x={CX} y={CY + 4} textAnchor="middle" fontSize="12" fontWeight="700" fill="#fff">
            AI
          </text>
          {nodes.map((n) => {
            const p = place(n.angle);
            const r = nodeRadius(n.value, max);
            return (
              <g key={`${n.id}-node`} data-testid={`node-${n.id}`} data-value={n.value}>
                <circle cx={p.x} cy={p.y} r={r} fill="#fff" stroke={n.tone} strokeWidth="2.5" filter="url(#core-shadow)" />
                <text x={p.x} y={p.y + 4} textAnchor="middle" fontSize="12" fontWeight="700" fill="#0b1020">
                  {n.value}
                </text>
                <text x={p.x} y={p.y + r + 13} textAnchor="middle" fontSize="10" fill="#475569">
                  {n.label}
                </text>
              </g>
            );
          })}
        </svg>
      </Tilt>
      <ul className="sr-only">
        {nodes.map((n) => (
          <li key={n.id}>
            {n.label}: {n.value}
          </li>
        ))}
      </ul>
    </Card>
  );
}
