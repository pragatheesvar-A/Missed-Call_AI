"use client";

import { useEffect, useState, useRef } from "react";
import { PhoneIcon, SparkleIcon } from "@/components/ui/icons";
import { LiveDot } from "@/components/ui/data";
import { cx } from "@/components/ui/primitives";

export interface AllocatedTechnician {
  id: string;
  name: string;
  phone?: string;
  service: string;
  status: "dispatched" | "en_route" | "arrived" | "completed";
  etaMinutes: number;
  distanceKm: number;
  rating: number;
  lat: number;
  lng: number;
}

interface LiveAllocationTrackerProps {
  userLocation: { lat: number; lng: number } | null;
  selectedBusinessTitle?: string;
  onLocationUpdate?: (coords: { lat: number; lng: number }) => void;
  className?: string;
}

export function LiveAllocationTracker({
  userLocation,
  selectedBusinessTitle,
  onLocationUpdate,
  className,
}: LiveAllocationTrackerProps) {
  const [trackingActive, setTrackingActive] = useState(false);
  const [accuracy, setAccuracy] = useState<number | null>(null);
  const [allocatedUnit, setAllocatedUnit] = useState<AllocatedTechnician | null>(null);
  const [allocating, setAllocating] = useState(false);
  const watchIdRef = useRef<number | null>(null);

  // Start / stop live GPS tracking
  function toggleLiveGps() {
    if (trackingActive) {
      if (watchIdRef.current !== null && navigator.geolocation) {
        navigator.geolocation.clearWatch(watchIdRef.current);
        watchIdRef.current = null;
      }
      setTrackingActive(false);
    } else {
      if (!navigator.geolocation) return;
      setTrackingActive(true);
      watchIdRef.current = navigator.geolocation.watchPosition(
        (pos) => {
          setAccuracy(Math.round(pos.coords.accuracy));
          const coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
          if (onLocationUpdate) onLocationUpdate(coords);
        },
        () => {
          setTrackingActive(false);
        },
        { enableHighAccuracy: true, maximumAge: 10000, timeout: 15000 }
      );
    }
  }

  // Clean up geolocation on unmount
  useEffect(() => {
    return () => {
      if (watchIdRef.current !== null && navigator.geolocation) {
        navigator.geolocation.clearWatch(watchIdRef.current);
      }
    };
  }, []);

  // Simulate or execute live AI technician allocation
  function requestAllocation() {
    setAllocating(true);
    setAllocatedUnit(null);

    setTimeout(() => {
      const baseLat = userLocation?.lat ?? 11.0168;
      const baseLng = userLocation?.lng ?? 76.9558;

      setAllocatedUnit({
        id: "unit-108",
        name: "Arun Kumar (Senior Technician)",
        phone: "+91 98432 10987",
        service: "AC Repair & Electrical Master",
        status: "dispatched",
        etaMinutes: 7,
        distanceKm: 2.1,
        rating: 4.9,
        lat: baseLat + 0.012,
        lng: baseLng + 0.009,
      });
      setAllocating(false);
    }, 1500);
  }

  return (
    <div
      className={cx(
        "rounded-2xl border border-slate-200 bg-white p-4 shadow-lift transition-all",
        className
      )}
      data-testid="live-allocation-tracker"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div className="flex items-center gap-2.5">
          <span className="relative flex h-3 w-3">
            <span
              className={cx(
                "animate-ping absolute inline-flex h-full w-full rounded-full opacity-75",
                trackingActive ? "bg-emerald-400" : "bg-indigo-400"
              )}
            />
            <span
              className={cx(
                "relative inline-flex rounded-full h-3 w-3",
                trackingActive ? "bg-emerald-500" : "bg-indigo-600"
              )}
            />
          </span>
          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-800">
              Live Location &amp; Allocation Radar
            </h4>
            <p className="text-[11px] text-slate-500">
              {trackingActive
                ? `GPS Active (±${accuracy ?? 10}m accuracy)`
                : userLocation
                ? `Location set: ${userLocation.lat.toFixed(4)}, ${userLocation.lng.toFixed(4)}`
                : "GPS standby • Click to lock real-time location"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleLiveGps}
            className={cx(
              "rounded-xl px-3 py-1.5 text-xs font-semibold transition flex items-center gap-1.5",
              trackingActive
                ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 hover:bg-emerald-100"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            )}
          >
            {trackingActive ? "📡 Live Tracking ON" : "📍 Enable Live GPS"}
          </button>

          {!allocatedUnit && (
            <button
              type="button"
              onClick={requestAllocation}
              disabled={allocating}
              className="rounded-xl bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-500 transition disabled:opacity-50 flex items-center gap-1.5"
            >
              <SparkleIcon className="h-3.5 w-3.5" />
              {allocating ? "Allocating..." : "Find Nearest Unit"}
            </button>
          )}
        </div>
      </div>

      {/* Allocation status / Dispatched technician card */}
      {allocatedUnit ? (
        <div className="mt-3.5 rounded-xl border border-emerald-200 bg-gradient-to-r from-emerald-50/70 via-white to-teal-50/50 p-3.5 animate-fade-in">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
              <LiveDot tone="success" pulse /> ALLOCATED &amp; EN ROUTE
            </span>
            <span className="text-xs font-bold text-emerald-700">
              ETA: ~{allocatedUnit.etaMinutes} mins ({allocatedUnit.distanceKm} km)
            </span>
          </div>

          <div className="mt-2.5 flex items-center justify-between">
            <div>
              <p className="text-sm font-bold text-slate-900">{allocatedUnit.name}</p>
              <p className="text-xs text-slate-500">
                {allocatedUnit.service} • ⭐ {allocatedUnit.rating}/5.0 rating
              </p>
            </div>
            {allocatedUnit.phone && (
              <a
                href={`tel:${allocatedUnit.phone}`}
                className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-500 transition"
              >
                <PhoneIcon className="h-3.5 w-3.5" /> Call Unit
              </a>
            )}
          </div>

          {selectedBusinessTitle && (
            <p className="mt-2 pt-2 border-t border-emerald-100 text-[11px] text-slate-500">
              Matched from <span className="font-semibold text-slate-700">{selectedBusinessTitle}</span> service hub.
            </p>
          )}
        </div>
      ) : allocating ? (
        <div className="mt-3.5 flex items-center gap-3 rounded-xl border border-indigo-100 bg-indigo-50/40 p-3 text-xs text-indigo-700">
          <div className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
          <span>Scanning service grid for fastest available certified technician...</span>
        </div>
      ) : null}
    </div>
  );
}
