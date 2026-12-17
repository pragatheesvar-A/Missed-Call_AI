import Link from "next/link";
import { Card, PageHeader, linkButton } from "@/components/ui/primitives";

const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL;

const FAQ = [
  ["What happens when a call is missed?", "MissedCall AI notices the missed call, messages the customer on WhatsApp (once you have confirmed caller consent in Settings), chats to collect the service, location and a good time, scores the lead and offers an appointment."],
  ["Why didn't a customer get a message?", "Open Missed Calls and select the call. It says exactly why: for example caller consent not confirmed, the assistant is paused, or the number is not a mobile."],
  ["Can I take over a chat?", "Yes. Open the conversation and choose “Take over conversation”. The assistant stops replying until you hand it back."],
  ["Will the assistant invent prices or times?", "No. It never states prices, and an appointment is only shown as confirmed after your calendar confirms it."],
  ["Is my customers' data safe?", "Only your team can see it. Sensitive credentials never reach the browser, and you can erase a customer's data on request."],
];

export default function HelpPage() {
  return (
    <>
      <PageHeader title="Help & support" description="Answers to common questions, and how to reach us." />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {FAQ.map(([q, a]) => (
            <details key={q} className="group rounded-xl border border-line bg-white px-5 py-4 shadow-card open:shadow-lift">
              <summary className="cursor-pointer list-none text-sm font-semibold text-slate-900 marker:hidden [&::-webkit-details-marker]:hidden">
                <span className="flex items-center justify-between gap-3">{q}<span className="text-slate-500 transition group-open:rotate-45" aria-hidden="true">+</span></span>
              </summary>
              <p className="mt-2.5 text-sm leading-relaxed text-slate-600">{a}</p>
            </details>
          ))}
        </div>
        <Card title="Need a hand?">
          <p className="text-sm text-slate-600">Check your setup first. Most questions are answered by the connection status in Settings.</p>
          <div className="mt-4 flex flex-col gap-2">
            <Link href="/settings" className={linkButton("secondary")}>Review your setup</Link>
            {SUPPORT_EMAIL ? <a href={`mailto:${SUPPORT_EMAIL}`} className={linkButton("primary")}>Email support</a> : null}
          </div>
        </Card>
      </div>
    </>
  );
}
