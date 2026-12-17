import type { Metadata, Viewport } from "next";
import { Inter, Plus_Jakarta_Sans, Bricolage_Grotesque } from "next/font/google";
import { connection } from "next/server";
import "./globals.css";

const inter = Inter({ variable: "--font-inter", subsets: ["latin"], display: "swap" });
const jakarta = Plus_Jakarta_Sans({
  variable: "--font-jakarta",
  subsets: ["latin"],
  display: "swap",
  weight: ["500", "600", "700", "800"],
});
const bricolage = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin"],
  display: "swap",
  weight: ["400", "500", "600", "700", "800"],
});

const SITE_NAME = "MissedCall AI";
const DESCRIPTION =
  "Never lose a customer to a missed call again. MissedCall AI follows up every missed call on WhatsApp within seconds, qualifies the lead with AI, and books the appointment — automatically.";
const BASE = process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000";

export const metadata: Metadata = {
  metadataBase: new URL(BASE),
  title: { default: SITE_NAME, template: "%s · MissedCall AI" },
  description: DESCRIPTION,
  keywords: [
    "missed call automation",
    "WhatsApp business bot",
    "AI receptionist India",
    "lead management software",
    "appointment booking automation",
    "AC repair business software",
    "local service business CRM",
  ],
  authors: [{ name: "MissedCall AI" }],
  creator: "MissedCall AI",
  publisher: "MissedCall AI",
  robots: { index: true, follow: true, googleBot: { index: true, follow: true } },
  openGraph: {
    title: SITE_NAME,
    description: DESCRIPTION,
    siteName: SITE_NAME,
    type: "website",
    locale: "en_IN",
    url: BASE,
  },
  twitter: {
    card: "summary_large_image",
    title: SITE_NAME,
    description: DESCRIPTION,
    site: "@missedcallai",
    creator: "@missedcallai",
  },
  verification: {
    // google: "your-google-site-verification-code",  // add when you have it
  },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0b1020" };

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  // Render every page per request: the Content-Security-Policy nonce (set in proxy.ts) is different each time,
  // and Next.js can only stamp it on scripts of pages rendered on demand. A statically prerendered page would
  // ship inline scripts with no nonce, and the browser would block them.
  await connection();
  return (
    <html lang="en" className={`${inter.variable} ${jakarta.variable} ${bricolage.variable}`} data-scroll-behavior="smooth">
      <body>{children}</body>
    </html>
  );
}
