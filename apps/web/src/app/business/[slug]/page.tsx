import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Link from "next/link";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { linkButton } from "@/components/ui/primitives";
import type { PublicBusiness } from "@/lib/api/types";
import { ReviewsSection } from "./reviews";

async function fetchBusiness(slug: string): Promise<PublicBusiness | null> {
  const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8010";
  try {
    const res = await fetch(`${apiBase}/api/public/business/${encodeURIComponent(slug)}`, {
      next: { revalidate: 60 },
    });
    if (res.status === 404) return null;
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null;
  }
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const biz = await fetchBusiness(slug);
  if (!biz) return { title: "Business not found — MissedCall AI" };
  return {
    title: `${biz.display_name} — ${biz.industry_label} | MissedCall AI`,
    description: biz.description ?? `${biz.display_name} — ${biz.industry_label} in ${biz.city ?? "your area"}. Call or book via WhatsApp.`,
    openGraph: {
      title: biz.display_name,
      description: biz.description ?? undefined,
    },
    alternates: { canonical: `/business/${slug}` },
  };
}

const DAYS: [string, string][] = [
  ["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"],
  ["thu", "Thursday"], ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"],
];

export default async function BusinessProfile({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const biz = await fetchBusiness(slug);
  if (!biz) notFound();

  const whatsappUrl = biz.public_whatsapp
    ? `https://wa.me/${biz.public_whatsapp.replace(/\D/g, "")}`
    : null;

  const directionsUrl = biz.latitude && biz.longitude
    ? `https://www.google.com/maps/dir/?api=1&destination=${biz.latitude},${biz.longitude}`
    : biz.address
    ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(biz.address)}`
    : null;

  const mapsEmbedSrc = biz.latitude && biz.longitude
    ? `https://www.google.com/maps/embed/v1/place?key=${process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY ?? ""}&q=${biz.latitude},${biz.longitude}&zoom=15`
    : null;

  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "LocalBusiness",
    "name": biz.display_name,
    "description": biz.description ?? undefined,
    "url": `${process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"}/business/${slug}`,
    ...(biz.public_whatsapp ? { "telephone": biz.public_whatsapp } : {}),
    ...(biz.address ? { "address": { "@type": "PostalAddress", "streetAddress": biz.address, "addressLocality": biz.city ?? "", "addressCountry": "IN" } } : {}),
    ...(biz.latitude && biz.longitude ? { "geo": { "@type": "GeoCoordinates", "latitude": biz.latitude, "longitude": biz.longitude } } : {}),
  };

  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark />
          </Link>
          <div className="flex items-center gap-3">
            <Link href="/services" className="text-sm text-slate-500 hover:text-slate-800 hidden sm:block">
              ← Find Services
            </Link>
            <Link href="/signup" className={linkButton("primary", "h-9 px-4 text-sm")}>
              List your business
            </Link>
          </div>
        </div>
      </header>

      <main className="min-h-screen bg-slate-50">
        <div className="mx-auto max-w-4xl px-5 py-8">
          {/* Back link */}
          <nav className="mb-4 text-sm text-slate-500">
            <Link href="/services" className="hover:text-indigo-600">Services</Link>
            {biz.city && biz.industry_slug && (
              <>
                <span className="mx-1.5">›</span>
                <Link href={`/services/${biz.city.toLowerCase()}/${biz.industry_slug}`} className="hover:text-indigo-600">
                  {biz.industry_label} in {biz.city}
                </Link>
              </>
            )}
            <span className="mx-1.5">›</span>
            <span className="text-slate-800">{biz.display_name}</span>
          </nav>

          <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
            {/* Left: main info */}
            <div className="flex flex-col gap-6">
              {/* Header card */}
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <div className="flex items-start gap-4">
                  <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-indigo-50 text-3xl">
                    {biz.industry === "ac_service" ? "❄️" : biz.industry === "plumbing" ? "🔧" : biz.industry === "electrical" ? "⚡" : biz.industry === "ro_service" ? "💧" : biz.industry === "carpentry" ? "🪵" : "🛠️"}
                  </div>
                  <div className="flex-1 min-w-0">
                    <h1 className="text-2xl font-bold text-slate-900">{biz.display_name}</h1>
                    <p className="mt-0.5 text-slate-500">{biz.industry_label}</p>
                    {biz.avg_rating !== null && biz.avg_rating !== undefined && (
                      <p className="mt-1 text-sm text-amber-600 font-medium">
                        ⭐ {biz.avg_rating.toFixed(1)}
                        <span className="text-slate-400 font-normal ml-1">({biz.review_count} review{biz.review_count !== 1 ? "s" : ""})</span>
                      </p>
                    )}
                    <p className="mt-1 text-sm text-slate-500">
                      {biz.area || biz.city
                        ? <>📍 {[biz.area, biz.city].filter(Boolean).join(", ")}</>
                        : <span className="text-slate-400">Service area not specified</span>}
                    </p>
                    {biz.address && (
                      <p className="mt-0.5 text-sm text-slate-400">{biz.address}</p>
                    )}
                  </div>
                </div>

                {biz.description && (
                  <p className="mt-4 text-slate-600 leading-relaxed">{biz.description}</p>
                )}

                {/* AI badge */}
                <div className="mt-4 rounded-xl bg-indigo-50/80 border border-indigo-100 px-4 py-3 text-sm text-indigo-700">
                  ⚡ <span className="font-medium">AI Receptionist active</span> — even if they miss your call, you&apos;ll get a WhatsApp follow-up within seconds.
                </div>
              </div>

              {/* Services & Pricing */}
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <h2 className="font-semibold text-slate-800 mb-3">Services &amp; Pricing</h2>
                {biz.services && biz.services.length > 0 ? (
                  <>
                    <ul className="flex flex-col gap-2 mb-4">
                      {biz.services.map((s, i) => (
                        <li key={i} className="flex items-start gap-2 text-sm text-slate-700">
                          <span className="mt-0.5 text-indigo-400">✓</span>
                          <span>
                            <span className="font-medium">{s.name}</span>
                            {s.description && <span className="text-slate-500"> — {s.description}</span>}
                          </span>
                        </li>
                      ))}
                    </ul>
                    <p className="text-xs text-slate-400 border-t border-slate-100 pt-3">
                      For exact pricing, please call or send a WhatsApp message.
                    </p>
                  </>
                ) : (
                  <div className="py-4 text-center text-sm text-slate-500">
                    <p className="text-2xl mb-2">📋</p>
                    <p>Service list not published yet.</p>
                    <p className="text-slate-400 text-xs mt-1">Call or WhatsApp to ask about availability and pricing.</p>
                  </div>
                )}
              </div>

              {/* Working hours */}
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <h2 className="font-semibold text-slate-800 mb-3">Opening hours</h2>
                {biz.working_hours && Object.keys(biz.working_hours).length > 0 ? (
                  <ul className="flex flex-col gap-1.5">
                    {DAYS.map(([key, label]) => {
                      const slots = biz.working_hours?.[key as keyof typeof biz.working_hours];
                      return (
                        <li key={key} className="flex justify-between text-sm">
                          <span className="text-slate-600">{label}</span>
                          <span className={slots && Array.isArray(slots) && slots.length > 0 ? "text-slate-800 font-medium" : "text-slate-400"}>
                            {slots && Array.isArray(slots) && slots.length > 0
                              ? slots.map((r: { start: string; end: string }) => `${r.start}–${r.end}`).join(", ")
                              : "Closed"}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="text-sm text-slate-400">Hours not listed — call to confirm availability.</p>
                )}
              </div>

              {/* Map embed */}
              {mapsEmbedSrc && process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY && (
                <div className="rounded-2xl overflow-hidden border border-slate-200 shadow-sm">
                  <iframe
                    title={`Map for ${biz.display_name}`}
                    src={mapsEmbedSrc}
                    width="100%"
                    height="280"
                    style={{ border: 0 }}
                    allowFullScreen
                    loading="lazy"
                    referrerPolicy="no-referrer-when-downgrade"
                  />
                </div>
              )}

              {/* Reviews */}
              <ReviewsSection slug={biz.slug!} />
            </div>

            {/* Right: sticky action card */}
            <div>
              <div className="sticky top-20 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm flex flex-col gap-3">
                <h2 className="font-semibold text-slate-800">Contact this business</h2>

                {biz.public_phone ? (
                  <a
                    href={`tel:${biz.public_phone}`}
                    className="flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 font-semibold text-white hover:bg-indigo-500 transition"
                  >
                    📞 Call Now
                  </a>
                ) : (
                  <div className="flex items-center justify-center gap-2 rounded-xl bg-slate-100 px-4 py-3 text-slate-400 text-sm">
                    Phone not listed
                  </div>
                )}

                {whatsappUrl && (
                  <a
                    href={whatsappUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex items-center justify-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 font-semibold text-emerald-700 hover:bg-emerald-100 transition"
                  >
                    💬 WhatsApp
                  </a>
                )}

                {directionsUrl && (
                  <a
                    href={directionsUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex items-center justify-center gap-2 rounded-xl border border-slate-200 px-4 py-3 text-sm font-medium text-slate-600 hover:border-indigo-200 hover:text-indigo-600 transition"
                  >
                    🗺️ Get Directions
                  </a>
                )}

                <p className="text-xs text-center text-slate-400 mt-1">
                  Powered by <Link href="/" className="text-indigo-500 hover:underline">MissedCall AI</Link>
                </p>
              </div>
            </div>
          </div>
        </div>
      </main>

      <footer className="border-t border-slate-200 bg-white py-6 mt-4">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 text-sm text-slate-500">
          <span className="flex items-center gap-2"><LogoMark className="h-6 w-6" /> MissedCall AI</span>
          <span className="flex gap-4">
            <Link href="/pricing" className="hover:text-slate-800">Pricing</Link>
            <Link href="/terms" className="hover:text-slate-800">Terms</Link>
            <Link href="/privacy" className="hover:text-slate-800">Privacy</Link>
          </span>
        </div>
      </footer>
    </>
  );
}
