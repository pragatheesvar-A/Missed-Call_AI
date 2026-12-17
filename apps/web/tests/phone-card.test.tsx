import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneCard } from "@/components/settings/phone-card";
import { FOLLOWUP_LABELS, followupLabel } from "@/lib/format";
import type { CallRecord, TelephonyStatus } from "@/lib/api/types";

const apiFetch = vi.fn();
const hooks = vi.hoisted(() => ({
  telephony: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  calls: { data: { items: [] as unknown[] } },
}));

vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/lib/api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "error"),
}));
vi.mock("@/lib/api/hooks", () => ({ useTelephony: () => hooks.telephony, useCalls: () => hooks.calls }));
vi.mock("@/lib/env", () => ({ getEnv: () => ({ apiBaseUrl: "https://api.example.com" }) }));

const status = (over: Partial<TelephonyStatus> = {}): TelephonyStatus => ({
  providers: [{ name: "exotel", configured: true, webhook_path: "/api/webhooks/telephony/exotel", ip_allowlist: false, api_verification: false }],
  numbers: [],
  consent: { confirmed: false, confirmed_at: null, basis: null },
  default_region: "IN",
  messaging_enabled: true,
  ...over,
});
const call = (over: Partial<CallRecord> = {}): CallRecord => ({
  id: "c1",
  provider: "exotel",
  direction: "inbound",
  from_phone: "+919876543210",
  to_phone: "+918041234567",
  status: "missed",
  raw_status: "missed-call",
  is_missed: true,
  duration_seconds: null,
  lead_id: "l1",
  followup_status: "queued",
  created_at: "2026-09-20T10:00:00Z",
  ...over,
});

beforeEach(() => {
  apiFetch.mockReset();
  hooks.telephony.data = status();
  hooks.telephony.error = undefined;
  hooks.telephony.isLoading = false;
  hooks.calls.data = { items: [] };
});

describe("PhoneCard number", () => {
  it("connects a number typed in any format and never sends credentials", async () => {
    apiFetch.mockResolvedValue({});
    render(<PhoneCard canEdit />);
    fireEvent.change(screen.getByLabelText(/Your Exotel number/), { target: { value: "080 4123 4567" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/telephony/number", { method: "PUT", body: { phone: "080 4123 4567", provider: "exotel" } }));
    expect(JSON.stringify(apiFetch.mock.calls[0])).not.toMatch(/token|secret/i);
  });

  it("removes a connected number", async () => {
    apiFetch.mockResolvedValue(undefined);
    hooks.telephony.data = status({ numbers: [{ id: "n1", phone: "+918041234567", provider: "exotel", label: null, status: "active" }] });
    render(<PhoneCard canEdit />);
    expect(screen.getByLabelText(/Your Exotel number/)).toHaveValue("+918041234567");
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/telephony/number/n1", { method: "DELETE" }));
  });

  it("shows the server's error, e.g. a number already used by another business", async () => {
    apiFetch.mockRejectedValue(new Error("This number is already connected to another business"));
    render(<PhoneCard canEdit />);
    fireEvent.change(screen.getByLabelText(/Your Exotel number/), { target: { value: "08041234567" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    expect(await screen.findByText(/already connected to another business/)).toBeInTheDocument();
  });

  it("rejects an obviously empty number without calling the server", () => {
    render(<PhoneCard canEdit />);
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it("warns when the provider is not configured on the server", () => {
    hooks.telephony.data = status({ providers: [{ name: "exotel", configured: false, webhook_path: "/x", ip_allowlist: false, api_verification: false }] });
    render(<PhoneCard canEdit />);
    expect(screen.getByText(/not configured on the server/)).toBeInTheDocument();
  });

  it("shows the webhook URL with a token placeholder, never a real token", () => {
    render(<PhoneCard canEdit />);
    expect(screen.getByTestId("telephony-webhook")).toHaveTextContent("https://api.example.com/api/webhooks/telephony/exotel?token=<EXOTEL_WEBHOOK_TOKEN>");
    expect(screen.getByText(/never shown here/)).toBeInTheDocument();
  });

  it("says a new number is waiting for approval and that its calls are ignored until then", () => {
    hooks.telephony.data = status({ numbers: [{ id: "n1", phone: "+918041234567", provider: "exotel", label: null, status: "pending" }] });
    render(<PhoneCard canEdit />);
    expect(screen.getByTestId("tel-pending")).toHaveTextContent("Waiting for approval");
    expect(screen.getByText(/Calls to it are ignored until it is approved/)).toBeInTheDocument();
  });

  it("is read-only for people who cannot edit", () => {
    render(<PhoneCard canEdit={false} />);
    expect(screen.getByLabelText(/Your Exotel number/)).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Connect number|Turn on/ })).not.toBeInTheDocument();
  });
});

describe("PhoneCard consent gate", () => {
  it("explains why follow-up is off and needs both a description and a confirmation", async () => {
    apiFetch.mockResolvedValue({});
    render(<PhoneCard canEdit />);
    expect(screen.getByText("Automatic WhatsApp follow-up is off")).toBeInTheDocument();
    expect(screen.getByText(/not one of the opt-in methods Meta lists/)).toBeInTheDocument();
    const turnOn = screen.getByRole("button", { name: "Turn on automatic follow-up" });
    expect(turnOn).toBeDisabled(); // needs the checkbox first

    fireEvent.click(screen.getByLabelText(/I confirm callers have been told/));
    fireEvent.change(screen.getByLabelText(/How are callers told/), { target: { value: "short" } });
    fireEvent.click(turnOn);
    expect(screen.getByRole("alert")).toHaveTextContent(/at least 10 characters/);
    expect(apiFetch).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/How are callers told/), { target: { value: "The call flow plays a WhatsApp notice" } });
    fireEvent.click(turnOn);
    await waitFor(() =>
      expect(apiFetch).toHaveBeenCalledWith("/integrations/telephony/consent", { method: "PUT", body: { basis: "The call flow plays a WhatsApp notice" } }),
    );
  });

  it("shows who confirmed what, and lets an admin turn it off", async () => {
    apiFetch.mockResolvedValue({});
    hooks.telephony.data = status({ consent: { confirmed: true, confirmed_at: "2026-09-20T10:00:00Z", basis: "IVR announcement" } });
    render(<PhoneCard canEdit />);
    const box = screen.getByTestId("consent-confirmed");
    expect(within(box).getByText(/IVR announcement/)).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/telephony/consent", { method: "DELETE" }));
  });

  it("does not offer to change consent to non-admins", () => {
    render(<PhoneCard canEdit={false} />);
    expect(screen.queryByLabelText(/How are callers told/)).not.toBeInTheDocument();
    hooks.telephony.data = status({ consent: { confirmed: true, confirmed_at: "2026-09-20T10:00:00Z", basis: "x".repeat(12) } });
    render(<PhoneCard canEdit={false} />);
    expect(screen.queryByRole("button", { name: "Turn off" })).not.toBeInTheDocument();
  });
});

describe("Recent calls", () => {
  it("says so when there are none", () => {
    render(<PhoneCard canEdit />);
    expect(screen.getByText("No calls received yet.")).toBeInTheDocument();
  });

  it("lists calls with their status, the reason for the follow-up outcome, and a lead link", () => {
    hooks.calls.data = {
      items: [
        call(),
        call({ id: "c2", from_phone: null, status: "completed", is_missed: false, lead_id: null, followup_status: null }),
        call({ id: "c3", status: "no_answer", followup_status: "skipped_consent_not_confirmed", lead_id: "l3" }),
      ],
    };
    render(<PhoneCard canEdit />);
    const list = screen.getByTestId("recent-calls");
    expect(within(list).getAllByText("+91 98765 43210", { selector: "p" })).toHaveLength(2); // two calls from the same person
    expect(within(list).getByText("Hidden number")).toBeInTheDocument();
    expect(within(list).getByText("Missed")).toBeInTheDocument();
    expect(within(list).getByText("Answered")).toBeInTheDocument();
    expect(within(list).getByText(/caller consent not confirmed/)).toBeInTheDocument();
    expect(within(list).getAllByRole("link", { name: "Lead" })[0]).toHaveAttribute("href", "/leads/l1");
  });
});

describe("follow-up labels", () => {
  it("has plain-language text for every reason the backend can give", () => {
    for (const code of [
      "queued",
      "existing_conversation",
      "skipped_consent_not_confirmed",
      "skipped_assistant_disabled",
      "skipped_not_whatsapp_capable",
      "skipped_opted_out",
      "skipped_recent_followup",
      "skipped_no_caller_id",
    ]) {
      expect(FOLLOWUP_LABELS[code]).toBeTruthy();
    }
    expect(followupLabel(null)).toBe("—");
    expect(followupLabel("something_new")).toBe("something_new"); // never blank, never crashes
  });
});
