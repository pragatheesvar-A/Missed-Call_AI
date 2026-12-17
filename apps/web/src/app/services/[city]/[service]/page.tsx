import type { Metadata } from "next";
import Link from "next/link";
import { LogoMark, Wordmark } from "@/components/layout/logo";
import { linkButton } from "@/components/ui/primitives";
import { CityServiceResults } from "./city-service-results";

const SERVICE_META: Record<string, { label: string; emoji: string }> = {
  "ac-repair":        { label: "AC Repair & Service",        emoji: "❄️" },
  "plumbing":         { label: "Plumbing",                    emoji: "🔧" },
  "electrical":       { label: "Electrical Work",             emoji: "⚡" },
  "appliance-repair": { label: "Appliance Repair",            emoji: "🛠️" },
  "ro-service":       { label: "RO & Water Purifier Service", emoji: "💧" },
  "carpentry":        { label: "Carpentry & Woodwork",        emoji: "🪵" },
};

function toTitle(slug: string) {
  return slug.split("-").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ city: string; service: string }>;
}): Promise<Metadata> {
  const { city, service } = await params;
  const cityName = toTitle(city);
  const meta = SERVICE_META[service];
  const serviceLabel = meta?.label ?? toTitle(service);
  const title = `Best ${serviceLabel} in ${cityName} — Instant WhatsApp Response`;
  const description = `Find trusted ${serviceLabel.toLowerCase()} providers in ${cityName}. Book instantly — AI replies on WhatsApp within seconds when you call.`;
  return {
    title,
    description,
    keywords: [
      `${serviceLabel.toLowerCase()} in ${cityName}`,
      `${serviceLabel.toLowerCase()} ${cityName}`,
      `best ${serviceLabel.toLowerCase()} ${cityName}`,
      `${cityName} ${serviceLabel.toLowerCase()} near me`,
      `${serviceLabel.toLowerCase()} booking ${cityName}`,
    ],
    openGraph: {
      title,
      description,
      url: `/services/${city}/${service}`,
      type: "website",
    },
    alternates: {
      canonical: `/services/${city}/${service}`,
    },
  };
}

export default async function ServiceCityPage({
  params,
}: {
  params: Promise<{ city: string; service: string }>;
}) {
  const { city, service } = await params;
  const cityName = toTitle(city);
  const meta = SERVICE_META[service];
  const serviceLabel = meta?.label ?? toTitle(service);

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark />
          </Link>
          <div className="flex items-center gap-3">
            <Link href="/services" className="text-sm text-slate-500 hover:text-slate-800 hidden sm:block">
              ← All services
            </Link>
            <Link href="/signup" className={linkButton("primary", "h-9 px-4 text-sm")}>
              List your business
            </Link>
          </div>
        </div>
      </header>

      <main className="min-h-screen bg-slate-50">
        {/* Breadcrumb */}
        <div className="bg-white border-b border-slate-200 px-5 py-4">
          <div className="mx-auto max-w-7xl">
            <nav className="mb-2 text-sm text-slate-500" aria-label="Breadcrumb">
              <Link href="/services" className="hover:text-indigo-600">Services</Link>
              <span className="mx-1.5">›</span>
              <span>{cityName}</span>
              <span className="mx-1.5">›</span>
              <span className="text-slate-800">{serviceLabel}</span>
            </nav>
            <h1 className="text-2xl font-bold text-slate-900">
              {meta?.emoji} {serviceLabel} in {cityName}
            </h1>
          </div>
        </div>

        {/* Interactive results (client component) */}
        <CityServiceResults city={cityName} service={service} serviceLabel={serviceLabel} />

        {/* Signup nudge */}
        <div className="mx-auto max-w-7xl px-5 pb-12">
          <div className="rounded-2xl border-2 border-dashed border-slate-300 bg-white p-8 text-center">
            <p className="text-slate-500 text-sm mb-1">
              Are you a {serviceLabel.toLowerCase()} provider in {cityName}?
            </p>
            <p className="font-semibold text-slate-800 mb-4">
              Get listed and never miss a customer call again.
            </p>
            <Link href="/signup" className={linkButton("primary", "min-h-10 px-5 text-sm")}>
              List your business free
            </Link>
          </div>
        </div>
      </main>

      <footer className="border-t border-slate-200 bg-white py-6">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-5 text-sm text-slate-500">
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
