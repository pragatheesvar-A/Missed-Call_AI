"use client";

import { useRouter } from "next/navigation";
import { useState, useEffect } from "react";
import Link from "next/link";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { Button, Input } from "@/components/ui/primitives";
import { getSupabaseBrowser } from "@/lib/supabase/client";

const LOCATION_KEY = "customer_location";

export interface CustomerLocation {
  city: string;
  area: string;
  lat?: number;
  lng?: number;
}

export function saveCustomerLocation(loc: CustomerLocation) {
  try { localStorage.setItem(LOCATION_KEY, JSON.stringify(loc)); } catch { /* private browsing */ }
}

export function loadCustomerLocation(): CustomerLocation | null {
  try {
    const raw = localStorage.getItem(LOCATION_KEY);
    return raw ? (JSON.parse(raw) as CustomerLocation) : null;
  } catch { return null; }
}

export default function CustomerWelcomePage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [step, setStep] = useState<"permission" | "manual">("permission");
  const [city, setCity] = useState("");
  const [area, setArea] = useState("");
  const [locating, setLocating] = useState(false);
  const [permissionError, setPermissionError] = useState<string | null>(null);

  useEffect(() => {
    getSupabaseBrowser()
      .auth.getUser()
      .then(({ data }) => {
        const n = data.user?.user_metadata?.display_name as string | undefined;
        if (n) setName(n);
      })
      .catch(() => { /* name display is best-effort */ });
  }, []);

  function handleAllow() {
    if (!navigator.geolocation) {
      setPermissionError("Geolocation is not supported by your browser.");
      setStep("manual");
      return;
    }
    setLocating(true);
    setPermissionError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        saveCustomerLocation({ city: "", area: "", lat: pos.coords.latitude, lng: pos.coords.longitude });
        setLocating(false);
        router.replace("/services/home");
      },
      () => {
        setLocating(false);
        setPermissionError("Location permission was not allowed. Please enter your location manually.");
        setStep("manual");
      },
      { timeout: 10000 }
    );
  }

  function handleManualSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!city.trim()) return;
    saveCustomerLocation({ city: city.trim(), area: area.trim() });
    router.replace("/services/home");
  }

  const displayName = name ? `, ${name}` : "";

  return (
    <div className="min-h-dvh bg-slate-50 flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark />
          </Link>
          <button type="button" onClick={() => router.replace("/services")}
            className="text-sm text-slate-500 hover:text-slate-800">
            Skip →
          </button>
        </div>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-12">
        <div className="w-full max-w-md">
          <div className="rounded-2xl border border-line bg-white p-6 shadow-card sm:p-8 text-center">
            {step === "permission" ? (
              <>
                <p className="text-5xl mb-4">📍</p>
                <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                  Find services near you{displayName}
                </h1>
                <p className="mt-2 text-sm text-slate-500 max-w-sm mx-auto">
                  Allow MissedCall AI to use your location to find nearby service providers.
                </p>

                <ul className="mt-5 space-y-2 text-sm text-slate-600 text-left max-w-xs mx-auto">
                  {[
                    "Find nearby businesses",
                    "Show relevant services",
                    "Calculate approximate distance",
                    "Display businesses on the map",
                    "Improve local service discovery",
                  ].map((item) => (
                    <li key={item} className="flex items-center gap-2">
                      <span className="text-emerald-500 text-base">✓</span> {item}
                    </li>
                  ))}
                </ul>

                {permissionError && (
                  <p className="mt-4 text-sm text-red-600 bg-red-50 rounded-xl px-3 py-2">{permissionError}</p>
                )}

                <div className="mt-6 flex flex-col gap-3">
                  <Button onClick={handleAllow} loading={locating} className="w-full">
                    📍 Allow Location
                  </Button>
                  <button type="button" onClick={() => setStep("manual")}
                    className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-50 transition">
                    Enter Location Manually
                  </button>
                </div>
              </>
            ) : (
              <>
                <p className="text-5xl mb-4">🗺️</p>
                <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                  Where are you looking?
                </h1>
                <p className="mt-2 text-sm text-slate-500">
                  Enter your city or area to find nearby service providers.
                </p>

                {permissionError && (
                  <p className="mt-3 text-sm text-amber-700 bg-amber-50 rounded-xl px-3 py-2">{permissionError}</p>
                )}

                <form onSubmit={handleManualSubmit} className="mt-6 space-y-3 text-left">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">City <span className="text-red-500">*</span></label>
                    <Input type="text" placeholder="e.g. Coimbatore" value={city}
                      onChange={(e) => setCity(e.target.value)} required autoFocus />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Area / Locality <span className="text-slate-400 font-normal">(optional)</span></label>
                    <Input type="text" placeholder="e.g. Gandhipuram" value={area}
                      onChange={(e) => setArea(e.target.value)} />
                  </div>
                  <Button type="submit" className="w-full" disabled={!city.trim()}>
                    Find Services
                  </Button>
                </form>

                <button type="button" onClick={() => setStep("permission")}
                  className="mt-3 text-sm text-indigo-600 hover:underline">
                  ← Try location again
                </button>
              </>
            )}
          </div>

          <p className="mt-4 text-center text-xs text-slate-400">
            Your location is used only to find nearby services and is never shared with businesses.
          </p>
        </div>
      </main>
    </div>
  );
}
