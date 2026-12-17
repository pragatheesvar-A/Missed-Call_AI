"use client";

import { useRouter } from "next/navigation";
import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { GoogleMap, type MapMarker } from "@/components/maps/google-map";
import { publicFetch } from "@/lib/api/client";
import type { PublicBusiness, DirectoryResult } from "@/lib/api/types";
import { cx } from "@/components/ui/primitives";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { loadCustomerLocation, saveCustomerLocation, type CustomerLocation } from "../welcome/page";

const SERVICES = [
  { slug: "ac-repair",        label: "AC Repair",        emoji: "❄️" },
  { slug: "plumbing",         label: "Plumbing",         emoji: "🔧" },
  { slug: "electrical",       label: "Electrical",       emoji: "⚡" },
  { slug: "appliance-repair", label: "Appliance Repair", emoji: "🛠️" },
  { slug: "ro-service",       label: "RO Service",       emoji: "💧" },
  { slug: "carpentry",        label: "Carpentry",        emoji: "🪚" },
];

function BusinessCard({ biz, active, onClick }: { biz: PublicBusiness; active: boolean; onClick: () => void }) {
  const whatsappUrl = biz.public_whatsapp
    ? `https://wa.me/${biz.public_whatsapp.replace(/\D/g, "")}`
    : null;
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onClick(); } }}
      className={cx(
        "cursor-pointer rounded-2xl border bg-white p-4 shadow-sm transition-all",
        active
          ? "border-indigo-400 ring-2 ring-indigo-200 shadow-md"
          : "border-slate-200 hover:shadow-md hover:border-indigo-200",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold text-slate-900 truncate">{biz.display_name}</h3>
          {(biz.area || biz.city) && (
            <p className="mt-0.5 text-sm text-slate-500">📍 {[biz.area, biz.city].filter(Boolean).join(", ")}</p>
          )}
          {biz.distance_km !== null && (
            <p className="mt-0.5 text-xs text-indigo-600 font-medium">📏 {biz.distance_km} km away</p>
          )}
        </div>
        <span className="shrink-0 rounded-xl bg-indigo-50 px-2 py-1 text-xs font-medium text-indigo-700">⚡ AI</span>
      </div>
      {biz.description && (
        <p className="mt-2 text-sm text-slate-600 line-clamp-2">{biz.description}</p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {biz.public_phone ? (
          <a href={`tel:${biz.public_phone}`} onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-500 transition">
            📞 Call Now
          </a>
        ) : (
          <span className="flex items-center gap-1.5 rounded-xl bg-slate-100 px-3 py-2 text-sm font-medium text-slate-400 cursor-not-allowed">
            📞 Call
          </span>
        )}
        {whatsappUrl && (
          <a href={whatsappUrl} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-100 transition">
            💬 WhatsApp
          </a>
        )}
        {biz.slug && (
          <Link href={`/business/${biz.slug}`} onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:border-indigo-200 hover:text-indigo-600 transition">
            View Profile →
          </Link>
        )}
        {biz.latitude && biz.longitude && (
          <a href={`https://www.google.com/maps/dir/?api=1&destination=${biz.latitude},${biz.longitude}`}
            target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}
            className="flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:border-indigo-200 hover:text-indigo-600 transition">
            🗺️ Directions
          </a>
        )}
      </div>
    </div>
  );
}

export default function CustomerHomePage() {
  const router = useRouter();
  const [userName, setUserName] = useState("");
  const [location, setLocation] = useState<CustomerLocation | null>(null);
  const [selectedService, setSelectedService] = useState("");
  const [query, setQuery] = useState("");
  const [city, setCity] = useState("");
  const [results, setResults] = useState<PublicBusiness[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showLocationEdit, setShowLocationEdit] = useState(false);
  const [newCity, setNewCity] = useState("");
  const [newArea, setNewArea] = useState("");

  useEffect(() => {
    // Load user name
    getSupabaseBrowser()
      .auth.getUser()
      .then(({ data }) => {
        if (!data.user) { router.replace("/services/login"); return; }
        const n = data.user.user_metadata?.display_name as string | undefined;
        if (n) setUserName(n);
      })
      .catch(() => { /* name display is best-effort; redirect already handled by middleware */ });
    // Load saved location — deferred to avoid synchronous setState in effect body
    void Promise.resolve().then(() => {
      const loc = loadCustomerLocation();
      if (loc) {
        setLocation(loc);
        setCity(loc.city);
      }
    });
  }, [router]);

  const search = useCallback(async (svc: string, loc: CustomerLocation | null) => {
    setLoading(true);
    try {
      const params: Record<string, string | number> = { limit: 20 };
      if (svc) params.service = svc;
      if (loc?.city) params.city = loc.city;
      if (loc?.lat !== undefined) params.lat = loc.lat;
      if (loc?.lng !== undefined) params.lon = loc.lng;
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

  function handleServicePick(slug: string) {
    setSelectedService(slug);
    setQuery(SERVICES.find((s) => s.slug === slug)?.label ?? "");
    search(slug, location);
  }

  function handleSearch(e?: React.FormEvent) {
    e?.preventDefault();
    search(selectedService || query, location ?? (city ? { city, area: "" } : null));
  }

  function saveNewLocation(e: React.FormEvent) {
    e.preventDefault();
    if (!newCity.trim()) return;
    const updated: CustomerLocation = {
      city: newCity.trim(),
      area: newArea.trim(),
      lat: location?.lat,
      lng: location?.lng,
    };
    saveCustomerLocation(updated);
    setLocation(updated);
    setCity(updated.city);
    setShowLocationEdit(false);
  }

  const markers: MapMarker[] = results
    .filter((b) => b.latitude && b.longitude)
    .map((b) => ({
      id: b.id,
      lat: b.latitude!,
      lng: b.longitude!,
      title: b.display_name,
      active: b.id === activeId,
    }));

  const locationLabel = location?.area
    ? `${location.area}, ${location.city}`
    : location?.city || "Location not set";

  return (
    <div className="min-h-dvh bg-slate-50 flex flex-col">
      {/* Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark />
          </Link>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => { setShowLocationEdit(true); setNewCity(location?.city ?? ""); setNewArea(location?.area ?? ""); }}
              className="flex items-center gap-1.5 text-sm text-slate-600 hover:text-indigo-600 transition"
            >
              <span>📍</span>
              <span className="hidden sm:inline truncate max-w-32">{locationLabel}</span>
              <span className="text-xs text-slate-400">Change</span>
            </button>
            <button
              type="button"
              onClick={() => getSupabaseBrowser().auth.signOut().then(() => router.replace("/services")).catch(() => router.replace("/services"))}
              className="text-xs text-slate-400 hover:text-slate-700"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1">
        {/* Welcome + search */}
        <section className="bg-white border-b border-slate-200 py-8 px-5">
          <div className="mx-auto max-w-3xl">
            {userName && (
              <p className="text-sm text-slate-500 mb-1">Hi, {userName} 👋</p>
            )}
            {location?.city && (
              <div className="flex items-center gap-1.5 text-sm text-indigo-600 mb-3">
                <span>📍</span>
                <span>Your location: <strong>{locationLabel}</strong></span>
              </div>
            )}
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              What service do you need?
            </h1>

            <form onSubmit={handleSearch} className="mt-4 flex flex-col gap-3 sm:flex-row">
              <div className="relative flex-1">
                <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400 text-sm">🔍</span>
                <input
                  type="text"
                  placeholder="Search for a service…"
                  value={query}
                  onChange={(e) => { setQuery(e.target.value); setSelectedService(""); }}
                  className="w-full rounded-xl border border-slate-200 bg-white pl-9 pr-4 py-3 text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-indigo-400"
                />
              </div>
              <button
                type="submit"
                disabled={loading}
                className="rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-60 transition whitespace-nowrap"
              >
                {loading ? "Searching…" : "Search"}
              </button>
            </form>

            {/* Service pills */}
            <div className="mt-3 flex flex-wrap gap-2">
              {SERVICES.map((s) => (
                <button
                  key={s.slug}
                  type="button"
                  onClick={() => handleServicePick(s.slug)}
                  className={cx(
                    "rounded-xl border px-3.5 py-1.5 text-sm font-medium transition",
                    selectedService === s.slug
                      ? "border-indigo-400 bg-indigo-50 text-indigo-700"
                      : "border-slate-200 bg-white text-slate-600 hover:border-indigo-200 hover:text-indigo-700",
                  )}
                >
                  {s.emoji} {s.label}
                </button>
              ))}
            </div>
          </div>
        </section>

        {/* Results area */}
        {searched || loading ? (
          <div className="mx-auto max-w-7xl px-5 py-6">
            {/* Desktop split */}
            <div className="hidden lg:grid lg:grid-cols-[420px_1fr] lg:gap-6 lg:h-[calc(100vh-220px)]">
              <div className="flex flex-col overflow-hidden">
                <p className="mb-3 text-sm font-medium text-slate-500">
                  {loading ? "Searching…" : `${results.length} result${results.length !== 1 ? "s" : ""}${location?.city ? ` near ${location.city}` : ""}`}
                </p>
                <div className="flex-1 overflow-y-auto pr-1 flex flex-col gap-3 pb-4">
                  {loading && [1, 2, 3].map((i) => (
                    <div key={i} className="animate-pulse rounded-2xl border border-slate-200 bg-white p-4 h-32" />
                  ))}
                  {!loading && results.length === 0 && (
                    <div className="flex flex-col items-center justify-center py-16 text-center">
                      <p className="text-4xl mb-3">🔍</p>
                      <p className="font-semibold text-slate-700">No providers found</p>
                      <p className="text-sm text-slate-500 mt-1">Try a different service or city</p>
                    </div>
                  )}
                  {results.map((biz) => (
                    <BusinessCard key={biz.id} biz={biz} active={activeId === biz.id}
                      onClick={() => setActiveId(biz.id === activeId ? null : biz.id)} />
                  ))}
                </div>
              </div>
              <GoogleMap markers={markers} onMarkerClick={(id) => setActiveId(id === activeId ? null : id)}
                center={location?.lat && location?.lng ? { lat: location.lat, lng: location.lng } : undefined}
                className="rounded-2xl border border-slate-200 h-full" />
            </div>

            {/* Mobile stacked */}
            <div className="lg:hidden flex flex-col gap-4">
              {markers.length > 0 && (
                <GoogleMap markers={markers} onMarkerClick={(id) => setActiveId(id === activeId ? null : id)}
                  center={location?.lat && location?.lng ? { lat: location.lat, lng: location.lng } : undefined}
                  className="h-64 w-full rounded-2xl border border-slate-200" />
              )}
              <p className="text-sm font-medium text-slate-500">
                {loading ? "Searching…" : `${results.length} result${results.length !== 1 ? "s" : ""}${location?.city ? ` near ${location.city}` : ""}`}
              </p>
              {loading && [1, 2, 3].map((i) => (
                <div key={i} className="animate-pulse rounded-2xl border border-slate-200 bg-white p-4 h-32" />
              ))}
              {results.map((biz) => (
                <BusinessCard key={biz.id} biz={biz} active={activeId === biz.id}
                  onClick={() => setActiveId(biz.id === activeId ? null : biz.id)} />
              ))}
            </div>
          </div>
        ) : (
          /* Browse by service before first search */
          <section className="mx-auto max-w-7xl px-5 py-10">
            <h2 className="text-lg font-semibold text-slate-800 mb-4">Services near you</h2>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {SERVICES.map((s) => (
                <button key={s.slug} type="button" onClick={() => handleServicePick(s.slug)}
                  className="group rounded-2xl border border-slate-200 bg-white p-5 shadow-sm text-left hover:shadow-md hover:border-indigo-200 transition-all">
                  <div className="text-3xl mb-3">{s.emoji}</div>
                  <h3 className="font-semibold text-slate-900">{s.label}</h3>
                  <p className="mt-1 text-sm text-indigo-600 group-hover:underline">
                    Find providers{location?.city ? ` in ${location.city}` : ""} →
                  </p>
                </button>
              ))}
            </div>

            {!location?.city && (
              <div className="mt-8 rounded-2xl bg-amber-50 border border-amber-200 p-6 text-center">
                <p className="text-2xl mb-2">📍</p>
                <p className="font-semibold text-slate-900">Set your location for better results</p>
                <p className="text-sm text-slate-600 mt-1">We&apos;ll show service providers closest to you.</p>
                <button type="button"
                  onClick={() => { setShowLocationEdit(true); setNewCity(""); setNewArea(""); }}
                  className="mt-4 inline-block rounded-xl bg-amber-500 px-5 py-2.5 text-sm font-semibold text-white hover:bg-amber-400 transition">
                  Set my location
                </button>
              </div>
            )}
          </section>
        )}
      </main>

      {/* Change location modal */}
      {showLocationEdit && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="w-full max-w-sm rounded-2xl bg-white p-6 shadow-2xl">
            <h2 className="font-semibold text-slate-900 mb-4">Change your location</h2>
            <form onSubmit={saveNewLocation} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">City *</label>
                <input type="text" placeholder="e.g. Coimbatore" value={newCity}
                  onChange={(e) => setNewCity(e.target.value)} required autoFocus
                  className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Area <span className="font-normal text-slate-400">(optional)</span></label>
                <input type="text" placeholder="e.g. Gandhipuram" value={newArea}
                  onChange={(e) => setNewArea(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400" />
              </div>
              <div className="flex gap-2 pt-1">
                <button type="submit" disabled={!newCity.trim()}
                  className="flex-1 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50 transition">
                  Save
                </button>
                <button type="button" onClick={() => setShowLocationEdit(false)}
                  className="flex-1 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-50 transition">
                  Cancel
                </button>
              </div>
            </form>
            <button type="button" onClick={() => router.push("/services/welcome")}
              className="mt-3 w-full text-center text-sm text-indigo-600 hover:underline">
              Use my current GPS location instead
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
