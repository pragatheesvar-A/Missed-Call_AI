"use client";

import { useMemo } from "react";
import { cx } from "@/components/ui/primitives";
import type { Lead } from "@/lib/api/types";

interface ServiceMapProps {
  leads: Lead[];
  className?: string;
}

interface LocationCluster {
  name: string;
  count: number;
  serviceTypes: string[];
}

/**
 * A lightweight, SVG-based service area map that visualizes where customers/leads are
 * located based on real lead `location` data. No external map library needed.
 *
 * This renders a bubble chart style visualization where each unique location is shown
 * as a sized bubble. Only leads with a non-empty `location` field are included.
 * Respects customer privacy — shows only aggregated location names, not coordinates.
 */
export function ServiceMap({ leads, className }: ServiceMapProps) {
  const clusters = useMemo(() => {
    const map = new Map<string, LocationCluster>();
    for (const lead of leads) {
      const loc = (lead.location ?? "").trim();
      if (!loc) continue;
      const key = loc.toLowerCase();
      const existing = map.get(key);
      if (existing) {
        existing.count++;
        if (lead.service_type && !existing.serviceTypes.includes(lead.service_type)) {
          existing.serviceTypes.push(lead.service_type);
        }
      } else {
        map.set(key, {
          name: loc,
          count: 1,
          serviceTypes: lead.service_type ? [lead.service_type] : [],
        });
      }
    }
    return [...map.values()].sort((a, b) => b.count - a.count).slice(0, 12);
  }, [leads]);

  if (clusters.length === 0) {
    return (
      <div className={cx("flex flex-col items-center justify-center py-10 text-center", className)} data-testid="service-map-empty">
        <svg className="mx-auto mb-3 h-12 w-12 text-slate-300" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z" />
          <circle cx="12" cy="10" r="3" />
        </svg>
        <p className="text-sm font-medium text-slate-500">No location data yet</p>
        <p className="mt-1 text-xs text-slate-400">Locations appear as leads share service addresses.</p>
      </div>
    );
  }

  const max = Math.max(1, ...clusters.map((c) => c.count));

  // Color palette for location bubbles
  const COLORS = [
    { bg: "bg-indigo-500", ring: "ring-indigo-200", text: "text-white" },
    { bg: "bg-violet-500", ring: "ring-violet-200", text: "text-white" },
    { bg: "bg-sky-500", ring: "ring-sky-200", text: "text-white" },
    { bg: "bg-emerald-500", ring: "ring-emerald-200", text: "text-white" },
    { bg: "bg-amber-500", ring: "ring-amber-200", text: "text-white" },
    { bg: "bg-rose-500", ring: "ring-rose-200", text: "text-white" },
    { bg: "bg-teal-500", ring: "ring-teal-200", text: "text-white" },
    { bg: "bg-fuchsia-500", ring: "ring-fuchsia-200", text: "text-white" },
    { bg: "bg-cyan-500", ring: "ring-cyan-200", text: "text-white" },
    { bg: "bg-pink-500", ring: "ring-pink-200", text: "text-white" },
    { bg: "bg-lime-600", ring: "ring-lime-200", text: "text-white" },
    { bg: "bg-orange-500", ring: "ring-orange-200", text: "text-white" },
  ];

  return (
    <div className={cx("space-y-3", className)} data-testid="service-map">
      {/* Bubble layout */}
      <div className="flex flex-wrap items-end gap-2.5">
        {clusters.map((cluster, i) => {
          const ratio = cluster.count / max;
          const size = Math.max(40, Math.round(40 + 40 * Math.sqrt(ratio)));
          const color = COLORS[i % COLORS.length];

          return (
            <div
              key={cluster.name}
              className="group relative flex flex-col items-center"
              title={`${cluster.name}: ${cluster.count} lead${cluster.count === 1 ? "" : "s"}${cluster.serviceTypes.length > 0 ? ` (${cluster.serviceTypes.slice(0, 3).join(", ")})` : ""}`}
            >
              <div
                className={cx(
                  "flex items-center justify-center rounded-full ring-2 shadow-sm transition-transform duration-200",
                  color.bg,
                  color.ring,
                  color.text,
                  "group-hover:scale-110",
                )}
                style={{ width: size, height: size }}
              >
                <span className="tnum text-xs font-bold">{cluster.count}</span>
              </div>
              <p className="mt-1.5 max-w-[72px] truncate text-center text-[10px] font-medium text-slate-600">
                {cluster.name}
              </p>
            </div>
          );
        })}
      </div>

      {/* Summary */}
      <div className="flex items-center gap-4 border-t border-line pt-3">
        <div>
          <p className="tnum text-lg font-semibold text-slate-900">{clusters.length}</p>
          <p className="text-xs text-slate-500">Service area{clusters.length === 1 ? "" : "s"}</p>
        </div>
        <div>
          <p className="tnum text-lg font-semibold text-slate-900">
            {clusters.reduce((s, c) => s + c.count, 0)}
          </p>
          <p className="text-xs text-slate-500">Leads with location</p>
        </div>
        {clusters[0] && (
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-slate-900">{clusters[0].name}</p>
            <p className="text-xs text-slate-500">Top service area</p>
          </div>
        )}
      </div>
    </div>
  );
}
