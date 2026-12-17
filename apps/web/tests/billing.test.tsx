import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BillingBanner } from "@/components/billing/billing-banner";
import { BillingPanel } from "@/components/billing/billing-panel";
import { startCheckout } from "@/components/billing/checkout";
import { formatMoney } from "@/lib/format";
import type { BillingCatalog, BillingSubscription } from "@/lib/api/types";

const apiFetch = vi.fn();
const hooks = vi.hoisted(() => ({
  sub: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  plans: { data: undefined as unknown },
  payments: { data: { items: [] as unknown[] } },
  invoices: { data: { items: [] as unknown[] } },
}));

vi.mock("@/lib/api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "error"),
}));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/lib/api/hooks", () => ({
  useBillingSubscription: () => hooks.sub,
  useBillingPlans: () => hooks.plans,
  usePayments: () => hooks.payments,
  useInvoices: () => hooks.invoices,
}));

// Prices exist only in this fixture, standing in for the API's catalogue.
const catalog: BillingCatalog = {
  trial_days: 14,
  trial_plan: "pro",
  trial_limits: { leads_per_month: 7, ai_replies_per_month: 13, phone_numbers: 1 },
  plans: [
    { code: "starter", name: "Starter", tagline: "t1", price_paise: 111_100, currency: "INR", period: "monthly", limits: { leads_per_month: 10, ai_replies_per_month: 20, phone_numbers: 1 }, features: [], purchasable: true },
    { code: "growth", name: "Growth", tagline: "t2", price_paise: 222_200, currency: "INR", period: "monthly", limits: { leads_per_month: 50, ai_replies_per_month: 100, phone_numbers: 2 }, features: ["calendar_booking"], purchasable: true },
    { code: "pro", name: "Pro", tagline: "t3", price_paise: 333_300, currency: "INR", period: "monthly", limits: { leads_per_month: 90, ai_replies_per_month: 900, phone_numbers: 5 }, features: ["calendar_booking", "custom_ai_persona"], purchasable: false },
  ],
};
const sub = (over: Partial<BillingSubscription> = {}): BillingSubscription => ({
  plan_code: "pro",
  status: "trialing",
  state: "trialing",
  allowed: true,
  reason: null,
  trial_ends_at: "2026-10-01T00:00:00Z",
  trial_days_left: 9,
  current_period_end: null,
  cancel_at_period_end: false,
  pending_plan_code: null,
  has_provider_subscription: false,
  usage: [
    { metric: "leads", used: 4, limit: 90 },
    { metric: "ai_replies", used: 900, limit: 900 },
  ],
  features: [],
  billing_configured: true,
  ...over,
});

beforeEach(() => {
  apiFetch.mockReset();
  hooks.sub.data = sub();
  hooks.sub.error = undefined;
  hooks.plans.data = catalog;
  hooks.payments.data = { items: [] };
  hooks.invoices.data = { items: [] };
});

describe("BillingPanel", () => {
  it("shows plans and prices exactly as the API returned them", () => {
    render(<BillingPanel canManage businessName="CoolAir" />);
    const cards = screen.getByTestId("plan-cards");
    expect(cards).toHaveTextContent(formatMoney(111_100));
    expect(cards).toHaveTextContent(formatMoney(222_200));
    expect(cards).toHaveTextContent(formatMoney(333_300));
    expect(cards).toHaveTextContent("Calendar booking");
    expect(cards).toHaveTextContent("Custom assistant persona");
  });

  it("shows the trial, the usage against the limits, and a full bar as full", () => {
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("subscription-state")).toHaveTextContent("Free trial · 9 days left");
    expect(screen.getByTestId("usage-leads")).toHaveTextContent("4 / 90");
    expect(screen.getByRole("progressbar", { name: "Assistant replies this month" })).toHaveAttribute("aria-valuenow", "100");
  });

  it("subscribing asks the server to create the subscription and never marks anything paid", async () => {
    apiFetch.mockResolvedValue({ provider_subscription_id: "sub_1", short_url: null, key_id: "rzp_test_x" });
    const open = vi.fn();
    (window as unknown as { Razorpay: unknown }).Razorpay = class {
      constructor(public options: Record<string, unknown>) {
        (window as unknown as { __opts: unknown }).__opts = options;
      }
      open = open;
    };
    render(<BillingPanel canManage businessName="CoolAir" />);
    fireEvent.click(screen.getByRole("button", { name: "Subscribe to Growth" }));
    await waitFor(() => expect(open).toHaveBeenCalled());
    expect(apiFetch).toHaveBeenCalledTimes(1);
    expect(apiFetch).toHaveBeenCalledWith("/billing/subscribe", { method: "POST", body: { plan: "growth" } });
    // completing payment in the window changes nothing on the server side from here
    const options = (window as unknown as { __opts: { handler: (r: unknown) => void } }).__opts;
    options.handler({ razorpay_payment_id: "pay_1", razorpay_subscription_id: "sub_1", razorpay_signature: "sig" });
    expect(apiFetch).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/Confirming your payment/)).toBeInTheDocument();
    delete (window as unknown as { Razorpay?: unknown }).Razorpay;
  });

  it("does not let an unpurchasable plan be bought", () => {
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByRole("button", { name: "Not available yet" })).toBeDisabled();
  });

  it("offers upgrade and downgrade on a live subscription and reports a request as a request", async () => {
    hooks.sub.data = sub({ plan_code: "growth", status: "active", state: "active", has_provider_subscription: true, trial_days_left: null, current_period_end: "2026-10-20T00:00:00Z" });
    apiFetch.mockResolvedValue({ message: "Downgrade scheduled for the end of your current billing period." });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByText("Current plan")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Downgrade to Starter" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Downgrade to Starter" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/billing/change-plan", { method: "POST", body: { plan: "starter" } }));
    expect(await screen.findByText(/scheduled for the end/)).toBeInTheDocument();
  });

  it("shows a requested change as pending until the provider confirms it", () => {
    hooks.sub.data = sub({ plan_code: "pro", status: "active", state: "active", has_provider_subscription: true, pending_plan_code: "starter" });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("current-plan")).toHaveTextContent("Pro");
    expect(screen.getByTestId("pending-change")).toHaveTextContent("Change to Starter requested");
  });

  it("explains a refused plan change with the server's reason", async () => {
    hooks.sub.data = sub({ plan_code: "starter", status: "active", state: "active", has_provider_subscription: true });
    apiFetch.mockRejectedValue(new Error("This subscription cannot be changed in place (UPI)"));
    render(<BillingPanel canManage businessName="CoolAir" />);
    fireEvent.click(screen.getByRole("button", { name: "Upgrade to Growth" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/cannot be changed in place/);
  });

  it("cancels only after confirmation", async () => {
    hooks.sub.data = sub({ status: "active", state: "active", has_provider_subscription: true });
    apiFetch.mockResolvedValue({ message: "Cancellation scheduled." });
    render(<BillingPanel canManage businessName="CoolAir" />);
    // First click reveals inline confirmation — nothing sent yet
    fireEvent.click(screen.getByRole("button", { name: "Cancel subscription" }));
    expect(apiFetch).not.toHaveBeenCalled();
    // Decline resets the state
    fireEvent.click(screen.getByRole("button", { name: "Keep plan" }));
    // Second attempt: open confirmation, then confirm
    fireEvent.click(screen.getByRole("button", { name: "Cancel subscription" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/billing/cancel", { method: "POST" }));
  });

  it("explains why a locked account is locked and does not claim a plan", () => {
    hooks.sub.data = sub({ state: "locked", allowed: false, reason: "trial_expired", trial_days_left: 0 });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("current-plan")).toHaveTextContent("No active plan");
    expect(screen.getByText("Your free trial has ended.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel subscription" })).not.toBeInTheDocument();
  });

  it("hides every purchase and cancel control from non-admins", () => {
    hooks.sub.data = sub({ status: "active", state: "active", has_provider_subscription: true });
    render(<BillingPanel canManage={false} businessName="CoolAir" />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("warns when payments are not configured on the server", () => {
    hooks.sub.data = sub({ billing_configured: false });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByText(/Payments are not configured/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Subscribe to Growth" })).toBeDisabled();
  });

  it("lists payments (with the failure reason) and invoices with a hosted link", () => {
    hooks.payments.data = {
      items: [
        { id: "p1", amount: 222_200, currency: "INR", status: "captured", method: "card", failure_reason: null, occurred_at: "2026-09-20T10:00:00Z" },
        { id: "p2", amount: 222_200, currency: "INR", status: "failed", method: "card", failure_reason: "Insufficient funds", occurred_at: "2026-08-20T10:00:00Z" },
      ],
    };
    hooks.invoices.data = {
      items: [{ id: "i1", invoice_number: "INV-1", status: "paid", amount: 222_200, tax_amount: null, currency: "INR", billing_start: null, billing_end: null, hosted_url: "https://rzp.io/i/x", issued_at: "2026-09-20T10:00:00Z" }],
    };
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("payments")).toHaveTextContent("Paid");
    expect(screen.getByTestId("payments")).toHaveTextContent("Insufficient funds");
    expect(screen.getByRole("link", { name: "View" })).toHaveAttribute("href", "https://rzp.io/i/x");
  });

  it("explains why no plan can be bought instead of showing only disabled buttons", () => {
    hooks.plans.data = { ...catalog, plans: catalog.plans.map((p) => ({ ...p, purchasable: false })) };
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("plans-not-purchasable")).toHaveTextContent("Online payment is not switched on yet");
  });

  it("marks the paid plan as current even with billing checks off", () => {
    hooks.sub.data = sub({ status: "active", state: "unenforced", has_provider_subscription: true });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByText("Current plan")).toBeInTheDocument();
    expect(screen.queryByTestId("stored-status")).not.toBeInTheDocument();
  });

  it("tells the owner the real saved status when billing checks are off", () => {
    hooks.sub.data = sub({ status: "cancelled", state: "unenforced" });
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("stored-status")).toHaveTextContent("Your saved subscription is cancelled");
    expect(screen.queryByText("Current plan")).not.toBeInTheDocument();
  });
});

describe("payment and invoice wording", () => {
  const pay = (id: string, status: string) => ({ id, amount: 222_200, currency: "INR", status, method: "card", failure_reason: null, occurred_at: "2026-09-20T10:00:00Z" });
  const inv = (id: string, status: string) => ({ id, invoice_number: `INV-${id}`, status, amount: 222_200, tax_amount: null, currency: "INR", billing_start: null, billing_end: null, hosted_url: null, issued_at: "2026-09-20T10:00:00Z" });

  it("every payment status the database allows reads as plain words, never raw codes", () => {
    hooks.payments.data = { items: [pay("a", "captured"), pay("b", "failed"), pay("c", "refunded"), pay("d", "pending")] };
    render(<BillingPanel canManage businessName="CoolAir" />);
    const list = screen.getByTestId("payments");
    for (const word of ["Paid", "Failed", "Refunded", "Pending"]) expect(list).toHaveTextContent(word);
    expect(list).not.toHaveTextContent("captured"); // the database word never reaches the screen
  });

  it("shows each invoice's status, and an unknown one as-is rather than hiding it", () => {
    hooks.invoices.data = { items: [inv("1", "paid"), inv("2", "partially_paid"), inv("3", "expired"), inv("4", "some_new_status")] };
    render(<BillingPanel canManage businessName="CoolAir" />);
    const list = screen.getByTestId("invoices");
    for (const word of ["Paid", "Partly paid", "Expired", "some_new_status"]) expect(list).toHaveTextContent(word);
  });

  it("shows whole-rupee prices without decimals and the amounts of history in rupees", () => {
    hooks.payments.data = { items: [pay("a", "captured")] };
    render(<BillingPanel canManage businessName="CoolAir" />);
    expect(screen.getByTestId("payments")).toHaveTextContent("₹2,222");
    expect(screen.getByTestId("payments")).not.toHaveTextContent("₹2,222.00");
  });
});

describe("startCheckout", () => {
  it("falls back to Razorpay's hosted page when the script cannot load", async () => {
    apiFetch.mockResolvedValue({ provider_subscription_id: "sub_1", short_url: "https://rzp.io/rzp/x", key_id: "k" });
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign }, writable: true });
    const original = document.body.appendChild.bind(document.body);
    vi.spyOn(document.body, "appendChild").mockImplementation((node) => {
      queueMicrotask(() => (node as HTMLScriptElement).onerror?.(new Event("error")));
      return original(document.createElement("i"));
    });
    await startCheckout("growth", "CoolAir", () => undefined);
    expect(assign).toHaveBeenCalledWith("https://rzp.io/rzp/x");
    vi.restoreAllMocks();
  });
});

describe("BillingBanner", () => {
  it.each([
    [{ state: "trialing", trial_days_left: 3 }, /Free trial: 3 days left/],
    [{ state: "past_due" }, /last payment failed/],
    [{ state: "cancelling" }, /ends at the close of the paid period/],
    [{ state: "locked", allowed: false }, /New calls are still saved as leads/],
  ])("shows the right message for %j", (over, text) => {
    hooks.sub.data = sub(over as Partial<BillingSubscription>);
    render(<BillingBanner />);
    expect(screen.getByTestId("billing-banner")).toHaveTextContent(text);
  });

  it("is silent when everything is fine or in development mode", () => {
    hooks.sub.data = sub({ state: "active" });
    const { unmount } = render(<BillingBanner />);
    expect(screen.queryByTestId("billing-banner")).not.toBeInTheDocument();
    unmount();
    hooks.sub.data = sub({ state: "unenforced" });
    render(<BillingBanner />);
    expect(screen.queryByTestId("billing-banner")).not.toBeInTheDocument();
  });
});
