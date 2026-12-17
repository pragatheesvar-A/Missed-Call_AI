import Link from "next/link";
import type { ReactNode } from "react";
import { FlowVisual } from "@/components/auth/flow-visual";
import { LogoMark, Wordmark } from "@/components/layout/logo";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1fr_1.1fr]">
      <aside className="relative hidden overflow-hidden bg-ink p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="aurora-glow" aria-hidden="true" />
        <div className="dot-grid" aria-hidden="true" />
        {/* subtle grid texture overlay */}
        <div className="pointer-events-none absolute inset-0 z-0 opacity-[0.03]" aria-hidden="true"
          style={{ backgroundImage: "linear-gradient(rgb(255 255 255) 1px, transparent 1px), linear-gradient(90deg, rgb(255 255 255) 1px, transparent 1px)", backgroundSize: "40px 40px" }} />
        <Link href="/" className="relative z-10 flex items-center gap-2.5" aria-label="MissedCall AI home"><LogoMark /><Wordmark dark /></Link>
        <div className="relative z-10 max-w-md">
          <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-500/10 px-3 py-1.5 text-xs font-medium text-violet-200 backdrop-blur-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-violet-400 animate-pulse" />
            For AC, plumbing, electrical and appliance repair businesses
          </p>
          <h2 className="text-[2rem] font-bold leading-[1.15] tracking-[-0.03em]" style={{ fontFamily: "var(--font-display)" }}>
            Never lose a customer because you{" "}
            <span className="bg-gradient-to-r from-violet-300 to-indigo-300 bg-clip-text text-transparent">missed a call.</span>
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-slate-400">
            Your AI receptionist replies in seconds — even at 2am. Qualify leads, book appointments, and recover revenue automatically.
          </p>
          <div className="mt-8">
            <FlowVisual />
          </div>
        </div>
        <div className="relative z-10 flex items-center gap-3">
          <div className="flex -space-x-2">
            {(["bg-violet-400","bg-indigo-400","bg-cyan-400"] as const).map((c, i) => (
              <div key={c} className={`h-7 w-7 rounded-full border-2 border-ink ${c} flex items-center justify-center text-[10px] font-bold text-white`}>
                {["J","M","R"][i]}
              </div>
            ))}
          </div>
          <p className="text-xs text-slate-400">14-day free trial · No card needed · Cancel any time</p>
        </div>
      </aside>

      <main className="flex items-center justify-center bg-gradient-to-b from-slate-50 to-white px-4 py-10 sm:px-8">
        <div className="w-full max-w-md animate-fade-up">
          <Link href="/" className="mb-6 flex items-center justify-center gap-2.5 lg:hidden" aria-label="MissedCall AI home"><LogoMark /><Wordmark /></Link>
          <p className="mb-6 text-center text-sm font-medium text-slate-500 lg:hidden">Never lose a customer because you missed a call.</p>
          <div className="rounded-2xl border border-line bg-white p-6 shadow-[0_4px_24px_-4px_rgb(11_16_32/0.08),0_1px_3px_rgb(11_16_32/0.05)] sm:p-8">{children}</div>
        </div>
      </main>
    </div>
  );
}
