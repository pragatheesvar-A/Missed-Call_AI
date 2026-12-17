import type { Metadata } from "next";
import "./landing.css";
import { LandingClient } from "@/components/landing/landing-client";

const SITE = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";

export const metadata: Metadata = {
  title: "MissedCall AI — Never Lose a Missed Call Lead Again",
  description:
    "When customers call and you miss it, MissedCall AI replies on WhatsApp in 3 seconds, qualifies the lead automatically, and puts a hot prospect in your dashboard.",
  keywords: [
    "missed call AI India",
    "WhatsApp business automation",
    "missed call to WhatsApp",
    "AI receptionist India",
    "lead generation India",
    "service business automation",
    "AC repair plumbing electrical",
    "local services India",
  ],
  openGraph: {
    title: "MissedCall AI — Never Lose a Missed Call Lead Again",
    description:
      "AI-powered missed call response for Indian service businesses. Instant WhatsApp reply, automatic lead qualification, live dashboard.",
    url: SITE,
    type: "website",
  },
  twitter: { card: "summary_large_image", site: "@missedcallai" },
  robots: { index: true, follow: true },
  alternates: { canonical: SITE },
};

const jsonLd = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "SoftwareApplication",
      name: "MissedCall AI",
      applicationCategory: "BusinessApplication",
      operatingSystem: "Web",
      offers: { "@type": "Offer", price: "2999", priceCurrency: "INR", priceValidUntil: "2026-12-31" },
      description: "AI-powered missed call response system for Indian service businesses.",
      url: SITE,
    },
    {
      "@type": "Organization",
      name: "MissedCall AI",
      url: SITE,
      logo: `${SITE}/logo.png`,
      sameAs: ["https://wa.me/message/missedcallai"],
    },
    {
      "@type": "FAQPage",
      mainEntity: [
        {
          "@type": "Question",
          name: "How does MissedCall AI work?",
          acceptedAnswer: {
            "@type": "Answer",
            text: "When a customer calls and you miss it, MissedCall AI instantly sends them a WhatsApp message within 3 seconds, qualifies the lead through AI conversation, and adds a hot lead to your dashboard.",
          },
        },
        {
          "@type": "Question",
          name: "Which businesses benefit most?",
          acceptedAnswer: {
            "@type": "Answer",
            text: "Service businesses like AC repair, plumbing, electrical, cleaning, and appliance repair benefit most.",
          },
        },
        {
          "@type": "Question",
          name: "Is there a free trial?",
          acceptedAnswer: {
            "@type": "Answer",
            text: "Yes, all plans include a 14-day free trial with no credit card required.",
          },
        },
      ],
    },
  ],
};

export default function LandingPage() {
  return (
    <div className="lp">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }}
      />
      <LandingClient />
    </div>
  );
}
