"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { GoogleMap, type MapMarker } from "@/components/maps/google-map";
import { publicFetch } from "@/lib/api/client";
import type { PublicBusiness, DirectoryResult } from "@/lib/api/types";
import { cx } from "@/components/ui/primitives";

const SERVICES = [
  { slug: "ac-repair", label: "AC Repair & Service", short: "AC Repair", emoji: "❄️", gradient: "from-sky-500 to-blue-600", cardBg: "bg-gradient-to-br from-sky-50 to-blue-50 border-sky-100", pill: "border-sky-200 bg-sky-50 text-sky-700 hover:bg-sky-100", pillActive: "border-sky-500 bg-sky-500 text-white" },
  { slug: "plumbing", label: "Plumbing", short: "Plumbing", emoji: "🔧", gradient: "from-blue-500 to-indigo-600", cardBg: "bg-gradient-to-br from-blue-50 to-indigo-50 border-blue-100", pill: "border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100", pillActive: "border-blue-500 bg-blue-500 text-white" },
  { slug: "electrical", label: "Electrical Work", short: "Electrical", emoji: "⚡", gradient: "from-amber-400 to-orange-500", cardBg: "bg-gradient-to-br from-amber-50 to-orange-50 border-amber-100", pill: "border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100", pillActive: "border-amber-500 bg-amber-500 text-white" },
  { slug: "appliance-repair", label: "Appliance Repair", short: "Appliances", emoji: "🛠️", gradient: "from-violet-500 to-purple-600", cardBg: "bg-gradient-to-br from-violet-50 to-purple-50 border-violet-100", pill: "border-violet-200 bg-violet-50 text-violet-700 hover:bg-violet-100", pillActive: "border-violet-500 bg-violet-500 text-white" },
  { slug: "ro-service", label: "RO & Water Purifier", short: "RO Service", emoji: "💧", gradient: "from-teal-500 to-emerald-500", cardBg: "bg-gradient-to-br from-teal-50 to-emerald-50 border-teal-100", pill: "border-teal-200 bg-teal-50 text-teal-700 hover:bg-teal-100", pillActive: "border-teal-500 bg-teal-500 text-white" },
  { slug: "carpentry", label: "Carpentry & Woodwork", short: "Carpentry", emoji: "🪵", gradient: "from-orange-500 to-amber-600", cardBg: "bg-gradient-to-br from-orange-50 to-amber-50 border-orange-100", pill: "border-orange-200 bg-orange-50 text-orange-700 hover:bg-orange-100", pillActive: "border-orange-500 bg-orange-500 text-white" },
];

function StarRow({ rating }: { rating: number }) {
  return (
    <span className="text-amber-500 text-xs leading-none" aria-label={`${rating} out of 5 stars`}>
      {"★".repeat(Math.round(rating))}{"☆".repeat(5 - Math.round(rating))}
    </span>
  );
}

function SkeletonCard() {
  return (
    <div className="animate-pulse rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
      <div className="flex gap-3 mb-3">
        <div className="h-12 w-12 rounded-xl bg-slate-100 shrink-0" />
        <div className="flex-1">
          <div className="h-4 w-40 bg-slate-200 rounded mb-2" />
          <div className="h-3 w-24 bg-slate-100 rounded" />
        </div>
      </div>
      <div className="h-3 w-full bg-slate-100 rounded mb-1.5" />
      <div className="h-3 w-2/3 bg-slate-100 rounded mb-4" />
      <div className="flex gap-2">
        <div className="h-9 w-24 bg-slate-100 rounded-xl" />
        <div className="h-9 w-28 bg-slate-100 rounded-xl" />
      </div>
    </div>
  );
}

function BusinessCard({ biz, active, onClick }: { biz: PublicBusiness; active: boolean; onClick: () => void }) {
  const whatsappUrl = biz.public_whatsapp ? `https://wa.me/${biz.public_whatsapp.replace(/\D/g, "")}` : null;
  const svc = SERVICES.find((s) => biz.industry === s.slug.replace("-", "_") || biz.industry_slug === s.slug);
  return (
    <div
      onClick={onClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onClick(); } }}
      className={cx(
        "group cursor-pointer rounded-2xl border bg-white p-5 shadow-sm transition-all hover:shadow-md",
        active
          ? "border-indigo-500 ring-2 ring-indigo-200 shadow-md"
          : "border-slate-200/90 hover:border-indigo-300"
      )}
    >
      {/* Header */}
      <div className="flex items-start gap-3.5">
        <div className={cx(
          "flex h-12 w-12 shrink-0 items-center justify-center rounded-xl text-2xl shadow-xs",
          svc ? svc.cardBg : "bg-indigo-50 border border-indigo-100 text-indigo-700"
        )}>
          {svc?.emoji ?? "🏢"}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="font-bold text-slate-900 text-base leading-snug">{biz.display_name}</h3>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
              ✓ Verified
            </span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-600">
            {biz.avg_rating != null && (
              <span className="flex items-center gap-1 bg-amber-50 px-1.5 py-0.5 rounded text-amber-800 ring-1 ring-amber-200 font-semibold">
                <StarRow rating={biz.avg_rating} />
                <span>{biz.avg_rating.toFixed(1)}</span>
                <span className="text-slate-400 font-normal">({biz.review_count})</span>
              </span>
            )}
            {(biz.area || biz.city) && (
              <span className="font-medium text-slate-500">📍 {[biz.area, biz.city].filter(Boolean).join(", ")}</span>
            )}
            {biz.distance_km != null && (
              <span className="rounded-md bg-indigo-50 px-1.5 py-0.5 text-xs font-semibold text-indigo-700">
                📏 {biz.distance_km} km away
              </span>
            )}
          </div>
          {biz.description && (
            <p className="mt-2 text-sm text-slate-600 line-clamp-2 leading-relaxed">{biz.description}</p>
          )}
        </div>
        <span className="shrink-0 self-start rounded-lg bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 ring-1 ring-indigo-100">
          ⚡ AI Verified
        </span>
      </div>

      {/* Actions */}
      <div className="mt-4 flex flex-wrap gap-2 pt-2 border-t border-slate-100">
        {biz.public_phone ? (
          <a
            href={`tel:${biz.public_phone}`}
            onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 shadow-xs transition"
          >
            📞 Call Now
          </a>
        ) : (
          <span className="flex items-center gap-1.5 rounded-xl bg-slate-100 px-3.5 py-2 text-xs font-medium text-slate-400 cursor-not-allowed">
            📞 Call
          </span>
        )}
        {whatsappUrl && (
          <a
            href={whatsappUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 transition"
          >
            💬 WhatsApp
          </a>
        )}
        {biz.slug && (
          <Link
            href={`/business/${biz.slug}`}
            onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:text-indigo-600 transition"
          >
            Profile →
          </Link>
        )}
        {biz.latitude && biz.longitude && (
          <a
            href={`https://www.google.com/maps/dir/?api=1&destination=${biz.latitude},${biz.longitude}`}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:text-indigo-600 transition"
          >
            🗺️ Directions
          </a>
        )}
      </div>
    </div>
  );
}

export function ServicesSearchPage() {
  const searchParams = useSearchParams();
  const router = useRouter();

  const [query, setQuery] = useState(searchParams.get("q") ?? "");
  const [city, setCity] = useState(searchParams.get("city") ?? "");
  const [selectedService, setSelectedService] = useState(searchParams.get("service") ?? "");
  const [results, setResults] = useState<PublicBusiness[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [userLocation, setUserLocation] = useState<{ lat: number; lng: number } | null>(null);
  const [geoLocating, setGeoLocating] = useState(false);
  const [locationName, setLocationName] = useState<string>("");
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const search = useCallback(async (svc: string, loc: string, lat?: number, lng?: number) => {
    setLoading(true);
    try {
      const params: Record<string, string | number> = { limit: 25 };
      if (svc) params.service = svc;
      if (loc) params.city = loc;
      if (lat !== undefined) params.lat = lat;
      if (lng !== undefined) params.lon = lng;
      const data = await publicFetch<DirectoryResult>("/directory", params);
      setResults(data.items);
      setSearched(true);
    } catch {
      setResults([]);
      setSearched(true);
    } finally {
      setLoading(false);
    }
  }, []);

  // Auto-load on mount
  useEffect(() => {
    const svc = searchParams.get("service") ?? "";
    const loc = searchParams.get("city") ?? "";
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void search(svc, loc);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Request user geolocation on click
  function requestLocation() {
    if (!navigator.geolocation) {
      alert("Geolocation is not supported by your browser");
      return;
    }
    setGeoLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        setUserLocation(coords);
        setLocationName("Your Current Location");
        setGeoLocating(false);
        search(selectedService || query, city, coords.lat, coords.lng);
      },
      (err) => {
        setGeoLocating(false);
        console.warn("Geolocation permission error:", err.message);
      },
      { timeout: 10000, enableHighAccuracy: true }
    );
  }

  function handleSearch(e?: React.FormEvent) {
    e?.preventDefault();
    const svc = selectedService || query;
    const params = new URLSearchParams();
    if (svc) params.set("service", svc);
    if (city) params.set("city", city);
    router.replace(`/services?${params.toString()}`, { scroll: false });
    search(svc, city, userLocation?.lat, userLocation?.lng);
  }

  function pickService(slug: string, label: string) {
    if (selectedService === slug) {
      setSelectedService("");
      setQuery("");
      router.replace(city ? `/services?city=${city}` : "/services", { scroll: false });
      search("", city, userLocation?.lat, userLocation?.lng);
      return;
    }
    setSelectedService(slug);
    setQuery(label);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      router.replace(`/services?service=${slug}${city ? `&city=${city}` : ""}`, { scroll: false });
      search(slug, city, userLocation?.lat, userLocation?.lng);
    }, 0);
  }

  function clearSearch() {
    setSearched(false);
    setSelectedService("");
    setQuery("");
    setCity("");
    setUserLocation(null);
    setLocationName("");
    router.replace("/services", { scroll: false });
    search("", "");
  }

  const markers: MapMarker[] = results
    .filter((b) => b.latitude && b.longitude)
    .map((b) => ({
      id: b.id,
      lat: b.latitude!,
      lng: b.longitude!,
      title: b.display_name,
      active: b.id === activeId,
      subtitle: [
        b.distance_km !== null ? `${b.distance_km} km away` : null,
        b.area ?? b.city ?? null,
      ]
        .filter(Boolean)
        .join(" · ") || undefined,
      profileUrl: b.slug ? `/business/${b.slug}` : undefined,
    }));

  return (
    <>
      {/* Search Header / Hero */}
      <section className="relative overflow-hidden bg-gradient-to-br from-indigo-950 via-slate-900 to-indigo-900 text-white border-b border-indigo-900/50">
        <div
          className="pointer-events-none absolute inset-0 opacity-25"
          style={{
            backgroundImage:
              "radial-gradient(circle at 20% 30%, #6366f1 0%, transparent 60%), radial-gradient(circle at 80% 80%, #2dd4bf 0%, transparent 50%)",
          }}
        />
        <div className="relative mx-auto max-w-5xl px-5 py-12 text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3.5 py-1 text-xs font-semibold text-indigo-300 mb-4 backdrop-blur-sm">
            <span>📍</span> Live Location &amp; Proximity Search
          </div>
          <h1 className="text-3xl font-extrabold sm:text-4xl tracking-tight">
            Find Trusted Local Service Providers Near You
          </h1>
          <p className="mt-2 text-base text-slate-300 max-w-2xl mx-auto">
            Search top-rated AC mechanics, electricians, plumbers &amp; repair specialists with instant Google Maps view and AI response.
          </p>

          {/* Search Inputs */}
          <form onSubmit={handleSearch} className="mt-6 flex flex-col gap-2.5 rounded-2xl bg-white/10 backdrop-blur-xl border border-white/20 p-3 sm:flex-row shadow-2xl">
            <div className="relative flex-1">
              <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-lg opacity-70">🔍</span>
              <input
                type="text"
                placeholder="Service – e.g. AC Repair, Plumbing…"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setSelectedService("");
                }}
                className="w-full rounded-xl border border-white/20 bg-white/10 pl-10 pr-4 py-2.5 text-sm text-white placeholder:text-slate-300 focus:outline-none focus:ring-2 focus:ring-indigo-400 transition"
              />
            </div>
            <div className="relative sm:w-60">
              <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-lg opacity-70">📍</span>
              <input
                type="text"
                placeholder={locationName || "City or Area (e.g. Chennai)"}
                value={city}
                onChange={(e) => {
                  setCity(e.target.value);
                  setLocationName("");
                }}
                className="w-full rounded-xl border border-white/20 bg-white/10 pl-10 pr-4 py-2.5 text-sm text-white placeholder:text-slate-300 focus:outline-none focus:ring-2 focus:ring-indigo-400 transition"
              />
            </div>

            <button
              type="button"
              onClick={requestLocation}
              disabled={geoLocating}
              title="Use current location"
              className="flex items-center justify-center gap-1.5 rounded-xl border border-emerald-400/40 bg-emerald-500/20 px-3.5 py-2.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/30 transition disabled:opacity-50"
            >
              {geoLocating ? (
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-emerald-300 border-t-transparent" />
              ) : (
                <span>🎯 Nearby</span>
              )}
            </button>

            <button
              type="submit"
              disabled={loading}
              className="rounded-xl bg-indigo-600 px-6 py-2.5 text-sm font-semibold text-white shadow-md hover:bg-indigo-500 disabled:opacity-60 transition active:scale-95"
            >
              {loading ? "Searching…" : "Search"}
            </button>
          </form>

          {/* Quick Service Category Chips */}
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {SERVICES.map((s) => (
              <button
                key={s.slug}
                type="button"
                onClick={() => pickService(s.slug, s.short)}
                className={cx(
                  "rounded-full border px-3 py-1.5 text-xs font-semibold transition shadow-xs",
                  selectedService === s.slug
                    ? "border-white bg-white text-indigo-900 shadow-md scale-105"
                    : "border-white/20 bg-white/5 text-slate-200 hover:bg-white/15"
                )}
              >
                {s.emoji} {s.short}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* Main Results & Map Grid */}
      <section className="mx-auto max-w-7xl px-5 py-8">
        <div className="flex items-center justify-between mb-6 pb-3 border-b border-slate-200">
          <div>
            <h2 className="text-xl font-bold text-slate-900">
              {searched
                ? results.length > 0
                  ? `Showing ${results.length} Verified Service Provider${results.length === 1 ? "" : "s"}`
                  : "No listings found in this area yet"
                : "Top Verified Service Businesses"}
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              {userLocation
                ? "Sorted by distance from your current location"
                : "Click on any shop card or map pin to see direct contact details and directions"}
            </p>
          </div>
          {(selectedService || query || city || userLocation) && (
            <button
              onClick={clearSearch}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 bg-indigo-50 hover:bg-indigo-100 px-3 py-1.5 rounded-lg transition"
            >
              Reset Filters
            </button>
          )}
        </div>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Business Cards Column */}
          <div className="lg:col-span-7 space-y-4">
            {loading ? (
              Array.from({ length: 4 }).map((_, i) => <SkeletonCard key={i} />)
            ) : results.length > 0 ? (
              results.map((biz) => (
                <BusinessCard
                  key={biz.id}
                  biz={biz}
                  active={biz.id === activeId}
                  onClick={() => setActiveId(biz.id)}
                />
              ))
            ) : (
              <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-xs">
                <span className="text-4xl">🔍</span>
                <h3 className="mt-3 font-bold text-slate-800 text-lg">No matching businesses found</h3>
                <p className="mt-1 text-sm text-slate-500 max-w-md mx-auto">
                  Try searching a different city, selecting all categories, or using the &ldquo;🎯 Nearby&rdquo; button to find technicians close to you.
                </p>
                <button
                  onClick={clearSearch}
                  className="mt-4 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 transition"
                >
                  Show All Services
                </button>
              </div>
            )}
          </div>

          {/* Interactive Google Map Column */}
          <div className="lg:col-span-5">
            <div className="sticky top-20 rounded-2xl overflow-hidden border border-slate-300 shadow-md h-[550px] bg-slate-100 flex flex-col">
              <div className="px-4 py-2.5 bg-slate-900 text-white flex items-center justify-between text-xs font-semibold">
                <span className="flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                  Live Google Map Explorer
                </span>
                <span className="text-slate-400">
                  {markers.length} {markers.length === 1 ? "pin" : "pins"} on map
                </span>
              </div>
              <div className="flex-1 w-full h-full">
                <GoogleMap
                  markers={markers}
                  customerLocation={userLocation ?? undefined}
                  onMarkerClick={(id) => setActiveId(id)}
                  className="h-full w-full"
                />
              </div>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
