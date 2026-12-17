import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DELIVERY_LABEL, DeliveryStatus } from "@/components/conversations/delivery-status";
import { WhatsAppCard } from "@/components/settings/whatsapp-card";
import type { Message, WhatsAppStatus } from "@/lib/api/types";

const apiFetch = vi.fn();
const hooks = vi.hoisted(() => ({
  whatsapp: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
}));

vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate: vi.fn() }) }));
vi.mock("@/lib/api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "error"),
}));
vi.mock("@/lib/api/hooks", () => ({ useWhatsAppStatus: () => hooks.whatsapp }));
vi.mock("@/lib/env", () => ({ getEnv: () => ({ apiBaseUrl: "https://api.example.com" }) }));

const message = (over: Partial<Message> = {}): Message => ({
  id: "m1",
  conversation_id: "c1",
  direction: "outbound",
  sender_type: "ai",
  message_type: "text",
  body: "hello",
  status: "sent",
  error_message: null,
  delivered_at: null,
  read_at: null,
  created_at: "2026-09-20T10:00:00Z",
  ...over,
});

const status = (over: Partial<WhatsAppStatus> = {}): WhatsAppStatus => ({
  provider: "whatsapp_cloud",
  enabled: true,
  credentials_configured: true,
  api_version: "v25.0",
  webhook_path: "/api/webhooks/whatsapp",
  channel: null,
  ...over,
});

beforeEach(() => {
  apiFetch.mockReset();
  hooks.whatsapp.data = status();
  hooks.whatsapp.error = undefined;
  hooks.whatsapp.isLoading = false;
});

describe("DeliveryStatus", () => {
  it.each(Object.entries(DELIVERY_LABEL))("shows %s as '%s'", (state, label) => {
    render(<DeliveryStatus message={message({ status: state, error_message: state === "failed" ? "x" : null })} />);
    expect(screen.getByTestId("delivery-status")).toHaveTextContent(label);
  });

  it("does not show delivery state for customer messages", () => {
    const { container } = render(<DeliveryStatus message={message({ direction: "inbound", status: "received" })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("does not offer a retry for messages that were delivered", () => {
    render(<DeliveryStatus message={message({ status: "delivered" })} />);
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("explains a failure and lets the owner retry it", async () => {
    apiFetch.mockResolvedValue({});
    render(<DeliveryStatus message={message({ status: "failed", error_message: "WhatsApp error 131047: window closed" })} />);
    expect(screen.getByText(/131047/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/messages/m1/retry", { method: "POST" }));
  });

  it("shows the server's reason if the retry itself is refused", async () => {
    apiFetch.mockRejectedValue(new Error("Only a failed WhatsApp message can be retried"));
    render(<DeliveryStatus message={message({ status: "failed" })} />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/Only a failed WhatsApp message/)).toBeInTheDocument();
  });
});

describe("WhatsAppCard", () => {
  it("connects a number with its templates and never sends credentials", async () => {
    apiFetch.mockResolvedValue({});
    render(<WhatsAppCard canEdit />);
    fireEvent.change(screen.getByLabelText("Phone number ID"), { target: { value: "109876543210987" } });
    fireEvent.change(screen.getByLabelText(/Display number/), { target: { value: "+919876500000" } });
    fireEvent.change(screen.getAllByLabelText("Approved template name")[0], { target: { value: "missed_call_v1" } });
    fireEvent.click(screen.getAllByLabelText("Business name")[0]);
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalled());
    const [path, options] = apiFetch.mock.calls[0];
    expect(path).toBe("/integrations/whatsapp/channel");
    expect(options.method).toBe("PUT");
    expect(options.body).toEqual({
      phone_number_id: "109876543210987",
      display_phone: "+919876500000",
      templates: { missed_call_greeting: { name: "missed_call_v1", language: "en", params: ["business_name"] }, reengagement: undefined },
    });
    expect(JSON.stringify(options.body)).not.toMatch(/token|secret/i);
  });

  it("rejects a phone number typed where the numeric ID belongs", () => {
    render(<WhatsAppCard canEdit />);
    fireEvent.change(screen.getByLabelText("Phone number ID"), { target: { value: "+91 98765 00000" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/numeric ID/);
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it("shows the webhook URL to paste into Meta, and no credential fields", () => {
    render(<WhatsAppCard canEdit />);
    expect(screen.getByTestId("webhook-url")).toHaveTextContent("https://api.example.com/api/webhooks/whatsapp");
    expect(screen.queryByLabelText(/token|secret/i)).not.toBeInTheDocument();
    expect(screen.getByText(/never shown here/)).toBeInTheDocument();
  });

  it("warns when sending is off or credentials are missing on the server", () => {
    hooks.whatsapp.data = status({ enabled: false, provider: "simulated", credentials_configured: false });
    const { unmount } = render(<WhatsAppCard canEdit />);
    expect(screen.getByText(/sending is off on this server/)).toBeInTheDocument();
    unmount();
    hooks.whatsapp.data = status({ credentials_configured: false });
    render(<WhatsAppCard canEdit />);
    expect(screen.getByRole("alert")).toHaveTextContent(/missing WhatsApp credentials/);
  });

  it("surfaces a rejected-credentials channel and allows disconnecting", async () => {
    apiFetch.mockResolvedValue(undefined);
    hooks.whatsapp.data = status({
      channel: {
        id: "ch1",
        phone_number_id: "109876543210987",
        display_phone: null,
        status: "error",
        last_error: "WhatsApp error 190: Access token expired or invalid",
        last_error_at: "2026-09-20T10:00:00Z",
        templates: { missed_call_greeting: { name: "missed_call_v1", language: "en", params: [] } },
      },
    });
    render(<WhatsAppCard canEdit />);
    expect(screen.getByRole("alert")).toHaveTextContent(/rejected our credentials.*190/);
    expect(screen.getByLabelText("Phone number ID")).toHaveValue("109876543210987");
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/whatsapp/channel", { method: "DELETE" }));
  });

  it("says a new connection is waiting for approval and that nothing is sent until then", () => {
    hooks.whatsapp.data = status({
      channel: { id: "ch2", phone_number_id: "109876543210987", display_phone: null, status: "pending", last_error: null, last_error_at: null, templates: {} },
    });
    render(<WhatsAppCard canEdit />);
    expect(screen.getByTestId("wa-pending")).toHaveTextContent("Waiting for approval");
    expect(screen.getByText(/Nothing is sent or received on it until it is approved/)).toBeInTheDocument();
  });

  it("is read-only for people who cannot edit", () => {
    render(<WhatsAppCard canEdit={false} />);
    expect(screen.queryByRole("button", { name: /Connect number|Save changes/ })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Phone number ID")).toBeDisabled();
    expect(screen.getByText(/Only owners and admins/)).toBeInTheDocument();
  });

  it("shows the server's error when saving fails", async () => {
    apiFetch.mockRejectedValue(new Error("This WhatsApp number is already connected to another business"));
    render(<WhatsAppCard canEdit />);
    fireEvent.change(screen.getByLabelText("Phone number ID"), { target: { value: "109876543210987" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect number" }));
    expect(await screen.findByText(/already connected to another business/)).toBeInTheDocument();
  });
});
