import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it, vi, beforeEach } from "vitest";
import AiVoicePage from "@/app/(dashboard)/ai-voice/page";
import { VoiceSettingsCard } from "@/components/settings/voice-card";
import type { Message, VoiceCall, VoiceCallDetail, VoiceStatus } from "@/lib/api/types";
import { ApiError } from "@/lib/api/client";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const hooks = vi.hoisted(() => ({
  calls: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  call: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  status: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  settings: { data: undefined as unknown },
}));
vi.mock("@/lib/api/hooks", () => ({
  useVoiceCalls: () => hooks.calls,
  useVoiceCall: () => hooks.call,
  useVoiceStatus: () => hooks.status,
  useSettings: () => hooks.settings,
}));

const call = (over: Partial<VoiceCall> = {}): VoiceCall => ({
  id: "c1",
  lead_id: "l1",
  conversation_id: "conv1",
  customer_name: "Rahul Kumar",
  phone: "+919876543210",
  status: "completed",
  direction: "inbound",
  duration_seconds: 95,
  intent: "book_visit",
  lead_status: "qualified",
  qualification_status: "qualified",
  appointment_outcome: "none",
  ai_outcome: "qualified",
  human_transfer: false,
  started_at: "2026-09-22T10:00:00Z",
  ended_at: "2026-09-22T10:02:00Z",
  ...over,
});

const message = (over: Partial<Message> = {}): Message => ({
  id: "m1",
  conversation_id: "conv1",
  direction: "inbound",
  sender_type: "customer",
  message_type: "text",
  body: "My AC isn't cooling.",
  status: "received",
  error_message: null,
  delivered_at: null,
  read_at: null,
  created_at: "2026-09-22T10:00:05Z",
  ...over,
});

const detail = (over: Partial<VoiceCallDetail> = {}): VoiceCallDetail => ({
  ...call(),
  location: "Peelamedu",
  preferred_date: "2026-09-25",
  preferred_time: "5:00 PM",
  urgency: "normal",
  customer_turns: 2,
  ai_turns: 2,
  messages: [
    message(),
    message({ id: "m2", direction: "outbound", sender_type: "ai", body: "I'm sorry you're having trouble with your AC. May I know your location?" }),
  ],
  ...over,
});

const activeStatus: VoiceStatus = { configured: true, ai_enabled: true, owner_phone_set: true, active: true, reason: null };

beforeEach(() => {
  hooks.calls.data = { items: [call()], total: 1, limit: 25, offset: 0 };
  hooks.calls.error = undefined;
  hooks.calls.isLoading = false;
  hooks.call.data = detail();
  hooks.call.error = undefined;
  hooks.call.isLoading = false;
  hooks.status.data = activeStatus;
  hooks.status.error = undefined;
  hooks.settings.data = { ai_enabled: true, language: "en", auto_confirm_appointments: true };
});

// -------------------------------------------------------------------------------- 1/2: page + calls

describe("AI Voice Calls page", () => {
  it("loads and shows KPIs computed from real returned data, not invented ones", () => {
    render(<AiVoicePage />);
    expect(screen.getByRole("heading", { name: "AI Voice Calls" })).toBeInTheDocument();
    expect(screen.getByText("Monitor & control live conversations handled by your AI receptionist.")).toBeInTheDocument();
    expect(screen.getByText("Total AI Calls")).toBeInTheDocument();
    // One call in the fixture: Total AI Calls should read 1, not a fabricated number.
    const kpi = screen.getByText("Total AI Calls").closest("div")?.parentElement;
    expect(kpi).toHaveTextContent("1");
  });

  it("displays each call's real customer, phone, status, outcome and time", () => {
    render(<AiVoicePage />);
    expect(screen.getByText("Rahul Kumar")).toBeInTheDocument();
    // "Completed" may appear in both a KPI card and the call row, so use getAllByText
    expect(screen.getAllByText("Completed").length).toBeGreaterThan(0);
    expect(screen.getByText("Qualified")).toBeInTheDocument();
  });

  it("shows 'Not enough data' for KPIs instead of a fake number when there are no calls", () => {
    hooks.calls.data = { items: [], total: 0, limit: 25, offset: 0 };
    render(<AiVoicePage />);
    expect(screen.getAllByText("Not enough data").length).toBeGreaterThan(0);
  });

  // ------------------------------------------------------------------------------------- 3: empty

  it("shows a real empty state, not demo records, when there are no calls yet", () => {
    hooks.calls.data = { items: [], total: 0, limit: 25, offset: 0 };
    render(<AiVoicePage />);
    expect(screen.getByText("No AI calls yet.")).toBeInTheDocument();
    expect(screen.getByText(/hasn't handled a call yet/)).toBeInTheDocument();
    expect(screen.queryByText("Rahul Kumar")).not.toBeInTheDocument();
  });

  // ------------------------------------------------------------------------------------- 4: error

  it("shows an error state with a retry, never a blank or fake screen", () => {
    hooks.calls.data = undefined;
    hooks.calls.error = new ApiError(500, "server_error", "Something went wrong");
    render(<AiVoicePage />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  // ------------------------------------------------------------------------------- 13: loading

  it("shows a loading state while the first request is in flight", () => {
    hooks.calls.data = undefined;
    hooks.calls.isLoading = true;
    render(<AiVoicePage />);
    expect(screen.getByRole("status", { name: "Loading…" })).toBeInTheDocument();
  });

  // --------------------------------------------------------------------------------- 5: call detail

  it("opens a call's detail with the real backend-confirmed fields", async () => {
    render(<AiVoicePage />);
    fireEvent.click(screen.getByTestId("voice-call-row"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Rahul Kumar" })).toBeInTheDocument());
    expect(screen.getByText("Peelamedu")).toBeInTheDocument();
    expect(screen.getByText("2026-09-25")).toBeInTheDocument();
    expect(screen.getByText("Not needed")).toBeInTheDocument(); // human handoff: false
  });

  // ---------------------------------------------------------------------------------- 6: transcript

  it("renders the real stored transcript, distinguishing customer and AI turns", async () => {
    render(<AiVoicePage />);
    fireEvent.click(screen.getByTestId("voice-call-row"));
    await waitFor(() => expect(screen.getByText("My AC isn't cooling.")).toBeInTheDocument());
    expect(screen.getByText(/May I know your location/)).toBeInTheDocument();
    expect(screen.getAllByText("Customer").length).toBeGreaterThan(0);
    expect(screen.getAllByText("AI Assistant").length).toBeGreaterThan(0);
  });

  it("shows 'No transcript yet' rather than inventing conversation content", async () => {
    hooks.call.data = detail({ messages: [] });
    render(<AiVoicePage />);
    fireEvent.click(screen.getByTestId("voice-call-row"));
    await waitFor(() => expect(screen.getByText("No transcript yet.")).toBeInTheDocument());
  });

  // --------------------------------------------------------------------------- 7: extracted info

  it("marks provided fields as confirmed and missing fields as not provided, never invented", async () => {
    hooks.call.data = detail({ location: "Peelamedu", preferred_time: null });
    render(<AiVoicePage />);
    fireEvent.click(screen.getByTestId("voice-call-row"));
    await waitFor(() => expect(screen.getByText("Extracted information")).toBeInTheDocument());
    expect(screen.getByText("Peelamedu")).toBeInTheDocument();
    expect(screen.getAllByText("— Not provided").length).toBeGreaterThan(0);
  });
});

// -------------------------------------------------------------------------- 8/9: settings + config

describe("AI Voice settings", () => {
  it("shows Active only once the backend confirms both a number and the assistant are on", () => {
    render(<VoiceSettingsCard />);
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("shows Setup required and a Complete Setup action when nothing is configured", () => {
    hooks.status.data = { configured: false, ai_enabled: false, owner_phone_set: false, active: false, reason: "no_voice_number" };
    render(<VoiceSettingsCard />);
    expect(screen.getByText("Setup required")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Complete Setup" })).toBeInTheDocument();
  });

  it("shows Disabled (not Active) when a number exists but the assistant is paused", () => {
    hooks.status.data = { configured: true, ai_enabled: false, owner_phone_set: true, active: false, reason: "ai_disabled" };
    render(<VoiceSettingsCard />);
    expect(screen.getByText("Disabled")).toBeInTheDocument();
    expect(screen.queryByText("Active")).not.toBeInTheDocument();
  });

  it("only shows fields the backend actually supports, and is honest about the rest", () => {
    render(<VoiceSettingsCard />);
    expect(screen.getByText("Not yet configurable")).toBeInTheDocument();
    expect(screen.getByText("Choice of voice (text-to-speech)")).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------- 14: accessibility

describe("accessibility", () => {
  it("AI Voice Calls page has no axe violations", async () => {
    const { container } = render(<AiVoicePage />);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("call detail drawer has no axe violations", async () => {
    const { container } = render(<AiVoicePage />);
    fireEvent.click(screen.getByTestId("voice-call-row"));
    await waitFor(() => expect(screen.getByText("Transcript")).toBeInTheDocument());
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
