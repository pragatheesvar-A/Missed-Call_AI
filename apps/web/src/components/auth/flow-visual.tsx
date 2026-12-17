import { CalendarIcon, ChatIcon, PhoneMissedIcon, SparkleIcon, TargetIcon } from "@/components/ui/icons";

// An illustration of what the product does, not live data: each stage lights up in turn.
const STAGES = [
  { icon: PhoneMissedIcon, title: "Missed call", text: "A customer calls at 7:42 pm. Nobody can pick up." },
  { icon: SparkleIcon, title: "AI answers", text: "Your AI receptionist replies on WhatsApp within seconds.", ai: true },
  { icon: ChatIcon, title: "Customer recovered", text: "“My AC isn't cooling. Can someone come tomorrow?”" },
  { icon: TargetIcon, title: "Lead qualified", text: "AC repair · Peelamedu · tomorrow evening" },
  { icon: CalendarIcon, title: "Appointment booked", text: "Confirmed for 5:00 pm, straight into your calendar." },
];

export function FlowVisual() {
  return (
    <ol className="flow-visual relative space-y-3" aria-label="How MissedCall AI turns a missed call into a booking">
      <span aria-hidden="true" className="absolute bottom-6 left-[21px] top-6 w-px bg-gradient-to-b from-violet-400/60 via-indigo-400/40 to-emerald-400/60" />
      {STAGES.map(({ icon: Icon, title, text, ai }, i) => (
        <li key={title} className="flow-stage relative flex items-start gap-4 rounded-2xl p-2 pr-4" style={{ animationDelay: `${i * 2}s` }}>
          <span
            className={`flow-dot relative z-10 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white ring-1 ring-white/15 ${ai ? "bg-violet-600" : i === STAGES.length - 1 ? "bg-emerald-600" : "bg-indigo-600"}`}
            style={{ animationDelay: `${i * 2}s` }}
          >
            <Icon className="h-5 w-5" />
          </span>
          <span className="pt-0.5">
            <span className="block text-sm font-semibold text-white">{title}</span>
            <span className="mt-0.5 block text-sm leading-snug text-slate-300">{text}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
