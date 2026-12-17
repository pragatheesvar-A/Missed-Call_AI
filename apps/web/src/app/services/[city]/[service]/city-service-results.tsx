"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { GoogleMap, type MapMarker } from "@/components/maps/google-map";
import { publicFetch } from "@/lib/api/client";
import type { PublicBusiness, DirectoryResult } from "@/lib/api/types";
import { cx } from "@/components/ui/primitives";

interface Props {
  city: string;
  service: string;
  serviceLabel: string;
}

export function CityServiceResults({ city, service, serviceLabel }: Props) {
  const [results, setResults] = useState<PublicBusiness[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeId, setActiveId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      try {
        const d = await publicFetch<DirectoryResult>("/directory", { service, city, limit: 20 });
        if (!cancelled) setResults(d.items);
      } catch {
        if (!cancelled) setResults([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [city, service]);

  const markers: MapMarker[] = results
    .filter((b) => b.latitude && b.longitude)
    .map((b) => ({
      id: b.id,
      lat: b.latitude!,
      lng: b.longitude!,
      title: b.display_name,
      active: b.id === activeId,
    }));

  const count = results.length;

  return (
    <div className="mx-auto max-w-7xl px-5 py-6 mb-4">
      <p className="mb-4 text-sm text-slate-500">
        {loading ? "Loading providers…" : `${count} verified provider${count !== 1 ? "s" : ""}`}
      </p>

      {/* Desktop: side-by-side */}
      <div className="hidden lg:grid lg:grid-cols-[420px_1fr] lg:gap-6" style={{ minHeight: 560 }}>
        <div className="flex flex-col gap-3 overflow-y-auto max-h-[600px] pr-1">
          {loading && [1, 2, 3].map((i) => (
            <div key={i} className="animate-pulse rounded-2xl border border-slate-200 bg-white p-4 h-40" />
          ))}
          {!loading && count === 0 && <EmptyState serviceLabel={serviceLabel} city={city} />}
          {results.map((biz) => (
            <ListingCard key={biz.id} biz={biz} active={activeId === biz.id} onClick={() => setActiveId(biz.id === activeId ? null : biz.id)} />
          ))}
        </div>
        <GoogleMap
          markers={markers}
          onMarkerClick={(id) => setActiveId(id === activeId ? null : id)}
          className="rounded-2xl border border-slate-200 h-[600px]"
        />
      </div>

      {/* Mobile: stacked */}
      <div className="lg:hidden flex flex-col gap-4">
        {markers.length > 0 && (
          <GoogleMap
            markers={markers}
            onMarkerClick={(id) => setActiveId(id === activeId ? null : id)}
            className="h-56 w-full rounded-2xl border border-slate-200"
          />
        )}
        {loading && [1, 2, 3].map((i) => (
          <div key={i} className="animate-pulse rounded-2xl border border-slate-200 bg-white p-4 h-40" />
        ))}
        {!loading && count === 0 && <EmptyState serviceLabel={serviceLabel} city={city} />}
        {results.map((biz) => (
          <ListingCard key={biz.id} biz={biz} active={activeId === biz.id} onClick={() => setActiveId(biz.id === activeId ? null : biz.id)} />
        ))}
      </div>
    </div>
  );
}

function EmptyState({ serviceLabel, city }: { serviceLabel: string; city: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center col-span-full">
      <p className="text-4xl mb-3">🔍</p>
      <p className="font-semibold text-slate-700">No {serviceLabel} providers in {city} yet</p>
      <p className="text-sm text-slate-500 mt-1">Be the first to get listed here.</p>
      <Link href="/signup" className="mt-4 inline-block rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 transition">
        List your business free
      </Link>
    </div>
  );
}

function ListingCard({ biz, active, onClick }: { biz: PublicBusiness; active: boolean; onClick: () => void }) {
  const whatsappUrl = biz.public_whatsapp
    ? `https://wa.me/${biz.public_whatsapp.replace(/\D/g, "")}`
    : null;

  return (
    <div
      onClick={onClick}
      className={cx(
        "cursor-pointer rounded-2xl border bg-white p-5 shadow-sm transition-all",
        active
          ? "border-indigo-400 ring-2 ring-indigo-200 shadow-md"
          : "border-slate-200 hover:shadow-md hover:border-indigo-200",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="font-semibold text-slate-900">{biz.display_name}</h2>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700 border border-emerald-200">
              ✓ Verified
            </span>
          </div>
          {(biz.area || biz.city) && (
            <p className="mt-1 text-sm text-slate-500">📍 {[biz.area, biz.city].filter(Boolean).join(", ")}</p>
          )}
          {biz.distance_km !== null && (
            <p className="mt-0.5 text-xs text-indigo-600 font-medium">📏 {biz.distance_km} km away</p>
          )}
        </div>
      </div>

      {biz.description && (
        <p className="mt-2 text-sm text-slate-600 line-clamp-2">{biz.description}</p>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        {biz.public_phone ? (
          <a href={`tel:${biz.public_phone}`} onClick={(e) => e.stopPropagation()} className="rounded-xl bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-500 transition">
            📞 Call
          </a>
        ) : null}
        {whatsappUrl && (
          <a href={whatsappUrl} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-100 transition">
            💬 WhatsApp
          </a>
        )}
        {biz.slug && (
          <Link href={`/business/${biz.slug}`} onClick={(e) => e.stopPropagation()} className="rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:border-indigo-200 hover:text-indigo-600 transition">
            Profile →
          </Link>
        )}
        {biz.latitude && biz.longitude && (
          <a
            href={`https://www.google.com/maps/dir/?api=1&destination=${biz.latitude},${biz.longitude}`}
            target="_blank" rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:border-indigo-200 hover:text-indigo-600 transition"
          >
            🗺️ Directions
          </a>
        )}
      </div>

      <div className="mt-3 rounded-xl bg-indigo-50/70 border border-indigo-100 px-3 py-2 text-xs text-indigo-700">
        ⚡ AI receptionist — missed calls get WhatsApp follow-up within seconds.
      </div>
    </div>
  );
}
