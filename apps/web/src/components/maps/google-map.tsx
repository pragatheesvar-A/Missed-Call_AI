"use client";

import { useEffect, useRef, useState } from "react";

export interface MapMarker {
  id: string;
  lat: number;
  lng: number;
  title: string;
  active?: boolean;
  /** Short preview text shown in the InfoWindow (e.g. distance or area) */
  subtitle?: string;
  /** URL to navigate to on "View" click inside InfoWindow */
  profileUrl?: string;
}

interface GoogleMapProps {
  markers: MapMarker[];
  center?: { lat: number; lng: number };
  zoom?: number;
  /** Customer's current GPS location — shown as a distinct blue dot */
  customerLocation?: { lat: number; lng: number };
  onMarkerClick?: (id: string) => void;
  className?: string;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type GMap = any;

declare global {
  interface Window {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    google: any;
    initGoogleMap?: () => void;
  }
}

let scriptLoaded = false;
let scriptLoading = false;
const callbacks: Array<() => void> = [];

function loadGoogleMaps(apiKey: string, cb: () => void) {
  if (scriptLoaded) { cb(); return; }
  callbacks.push(cb);
  if (scriptLoading) return;
  scriptLoading = true;
  window.initGoogleMap = () => {
    scriptLoaded = true;
    scriptLoading = false;
    callbacks.splice(0).forEach((fn) => fn());
  };
  const s = document.createElement("script");
  s.src = `https://maps.googleapis.com/maps/api/js?key=${apiKey}&callback=initGoogleMap&libraries=places`;
  s.async = true;
  s.defer = true;
  document.head.appendChild(s);
}

export function GoogleMap({ markers, center, zoom = 13, customerLocation, onMarkerClick, className }: GoogleMapProps) {
  const apiKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;
  const divRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<GMap | null>(null);
  const markersRef = useRef<Map<string, GMap>>(new Map());
  const infoWindowRef = useRef<GMap | null>(null);
  const customerMarkerRef = useRef<GMap | null>(null);
  const [ready, setReady] = useState(false);
  const error = !apiKey;

  useEffect(() => {
    if (!apiKey) return;
    loadGoogleMaps(apiKey, () => setReady(true));
  }, [apiKey]);

  // Init map once SDK ready
  useEffect(() => {
    if (!ready || !divRef.current) return;
    const defaultCenter = customerLocation ?? center ?? (markers[0] ? { lat: markers[0].lat, lng: markers[0].lng } : { lat: 11.0168, lng: 76.9558 });
    mapRef.current = new window.google.maps.Map(divRef.current, {
      center: defaultCenter,
      zoom,
      disableDefaultUI: false,
      mapTypeControl: false,
      streetViewControl: false,
      styles: [
        { featureType: "poi", elementType: "labels", stylers: [{ visibility: "off" }] },
      ],
    });
    infoWindowRef.current = new window.google.maps.InfoWindow();
  }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps

  // Customer location marker
  useEffect(() => {
    if (!mapRef.current || !ready) return;
    if (customerMarkerRef.current) {
      customerMarkerRef.current.setMap(null);
      customerMarkerRef.current = null;
    }
    if (!customerLocation) return;
    customerMarkerRef.current = new window.google.maps.Marker({
      position: customerLocation,
      map: mapRef.current,
      title: "Your location",
      icon: {
        path: window.google.maps.SymbolPath?.CIRCLE ?? 0,
        scale: 10,
        fillColor: "#2563eb",
        fillOpacity: 1,
        strokeColor: "#ffffff",
        strokeWeight: 3,
      },
      zIndex: 10,
    });
    mapRef.current.setCenter(customerLocation);
  }, [customerLocation, ready]);

  // Sync business markers
  useEffect(() => {
    if (!mapRef.current || !ready) return;
    markersRef.current.forEach((m) => m.setMap(null));
    markersRef.current.clear();

    markers.forEach((m) => {
      const marker = new window.google.maps.Marker({
        position: { lat: m.lat, lng: m.lng },
        map: mapRef.current!,
        title: m.title,
        icon: m.active
          ? { path: 0, scale: 10, fillColor: "#4f46e5", fillOpacity: 1, strokeColor: "#fff", strokeWeight: 2 }
          : { path: 0, scale: 8, fillColor: "#6366f1", fillOpacity: 0.85, strokeColor: "#fff", strokeWeight: 1.5 },
      });

      marker.addListener("click", () => {
        if (onMarkerClick) onMarkerClick(m.id);
        // Show InfoWindow with preview
        if (infoWindowRef.current) {
          const viewLink = m.profileUrl ? `<a href="${m.profileUrl}" style="color:#4f46e5;font-weight:600;font-size:12px;text-decoration:none;">View Profile →</a>` : "";
          const subtitleHtml = m.subtitle ? `<p style="margin:2px 0 4px;color:#64748b;font-size:12px;">${m.subtitle}</p>` : "";
          infoWindowRef.current.setContent(
            `<div style="font-family:system-ui,sans-serif;max-width:180px;padding:2px 0;">
              <p style="margin:0 0 2px;font-weight:600;font-size:13px;color:#0f172a;">${m.title}</p>
              ${subtitleHtml}
              ${viewLink}
            </div>`
          );
          infoWindowRef.current.open(mapRef.current, marker);
        }
      });

      markersRef.current.set(m.id, marker);
    });

    // Close info window when clicking map
    if (mapRef.current) {
      window.google.maps.event.clearListeners(mapRef.current, "click");
      mapRef.current.addListener("click", () => {
        if (infoWindowRef.current) infoWindowRef.current.close();
      });
    }

    // Fit bounds
    if (markers.length > 1) {
      const bounds = new window.google.maps.LatLngBounds();
      markers.forEach((m) => bounds.extend({ lat: m.lat, lng: m.lng }));
      if (customerLocation) bounds.extend(customerLocation);
      mapRef.current!.fitBounds(bounds, 60);
    } else if (markers.length === 1) {
      mapRef.current!.setCenter({ lat: markers[0].lat, lng: markers[0].lng });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [markers, ready]);

  if (!apiKey || error) {
    return (
      <div className={`flex items-center justify-center bg-slate-100 rounded-2xl border border-slate-200 ${className ?? "h-full"}`}>
        <div className="text-center px-6">
          <p className="text-4xl mb-3">🗺️</p>
          <p className="font-medium text-slate-700 text-sm">Map unavailable</p>
          <p className="text-slate-500 text-xs mt-1">Add NEXT_PUBLIC_GOOGLE_MAPS_API_KEY to enable</p>
        </div>
      </div>
    );
  }

  return (
    <div className={`relative overflow-hidden rounded-2xl ${className ?? "h-full"}`}>
      {!ready && (
        <div className="absolute inset-0 flex items-center justify-center bg-slate-100 z-10">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
        </div>
      )}
      <div ref={divRef} className="h-full w-full" />
    </div>
  );
}
