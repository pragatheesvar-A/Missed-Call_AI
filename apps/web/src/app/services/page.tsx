import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { ServicesSearchPage } from "./services-search";
import { LogoMark, Wordmark } from "@/components/layout/logo";

export const metadata: Metadata = {
  title: "Find Local Service Providers Near You — MissedCall AI",
  description:
    "Find trusted AC repair, plumbing, electrical and appliance repair services near you. All businesses use AI-powered appointment booking — they never miss your call.",
};

export default function ServicesPage() {
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-white/10 bg-indigo-700/95 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-5">
          <Link href="/" className="flex items-center gap-2.5" aria-label="MissedCall AI home">
            <LogoMark /><Wordmark dark />
          </Link>
          <div className="flex items-center gap-3">
            <Link href="/pricing" className="hidden sm:block text-sm text-white/70 hover:text-white transition">
              Pricing
            </Link>
            <Link href="/login" className="text-sm text-white/70 hover:text-white transition">
              Business login
            </Link>
            <Link href="/signup" className="rounded-xl bg-white px-4 py-2 text-sm font-semibold text-indigo-700 hover:bg-indigo-50 transition">
              List your business
            </Link>
          </div>
        </div>
      </header>

      <main className="min-h-screen bg-slate-50">
        <Suspense>
          <ServicesSearchPage />
        </Suspense>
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
