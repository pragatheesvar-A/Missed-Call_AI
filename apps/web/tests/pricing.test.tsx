import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PricingPage from "@/app/pricing/page";
import type { BillingCatalog } from "@/lib/api/types";

vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

// Deliberately NOT real prices: the page must show whatever the API says, and nothing of its own.
const catalog: BillingCatalog = {
  trial_days: 9,
  trial_plan: "pro",
  trial_limits: { leads_per_month: 7, ai_replies_per_month: 13, phone_numbers: 1 },
  plans: [
    { code: "starter", name: "Starter", tagline: "t1", price_paise: 111_100, currency: "INR", period: "monthly", limits: { leads_per_month: 11, ai_replies_per_month: 22, phone_numbers: 1 }, features: [], purchasable: false },
    { code: "growth", name: "Growth", tagline: "t2", price_paise: 222_200, currency: "INR", period: "monthly", limits: { leads_per_month: 33, ai_replies_per_month: 44, phone_numbers: 2 }, features: ["calendar_booking"], purchasable: false },
    { code: "pro", name: "Pro", tagline: "t3", price_paise: 333_300, currency: "INR", period: "monthly", limits: { leads_per_month: 55, ai_replies_per_month: 66, phone_numbers: 5 }, features: ["calendar_booking", "custom_ai_persona"], purchasable: false },
  ],
};

afterEach(() => vi.unstubAllGlobals());

describe("public pricing page", () => {
  it("shows exactly the plans, prices and trial length the backend returns (and asks for no login)", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => catalog });
    vi.stubGlobal("fetch", fetchMock);
    render(await PricingPage());

    expect(fetchMock.mock.calls[0][0]).toBe("http://api.test/api/public/plans");
    expect(JSON.stringify(fetchMock.mock.calls[0][1] ?? {})).not.toMatch(/authorization|cookie/i);
    const plans = screen.getByTestId("public-plans");
    for (const text of ["₹1,111", "₹2,222", "₹3,333", "Starter", "Growth", "Pro", "Calendar booking", "Custom assistant persona"]) {
      expect(plans).toHaveTextContent(text);
    }
    expect(screen.getByText(/free for 9 days/)).toBeInTheDocument();
    expect(screen.getByText(/up to 13 assistant replies and 7 new leads/)).toBeInTheDocument(); // from the API, not written here
    expect(screen.getAllByRole("link", { name: "Start free trial" }).every((a) => a.getAttribute("href") === "/signup")).toBe(true);
  });

  it("degrades to a clear message when the API cannot be reached, without crashing", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("connect ECONNREFUSED")));
    render(await PricingPage());
    expect(screen.getByText("Prices are unavailable right now")).toBeInTheDocument();
    expect(screen.queryByTestId("public-plans")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/ECONNREFUSED/); // internals are not shown
  });

  it("treats a server error the same way", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({}) }));
    render(await PricingPage());
    expect(screen.getByText("Prices are unavailable right now")).toBeInTheDocument();
  });

  it("still renders when the API response has no trial allowance (a cached or older response)", async () => {
    const older = { ...catalog };
    delete older.trial_limits;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => older }));
    render(await PricingPage());
    expect(screen.getByText(/free for 9 days/)).toBeInTheDocument();
    expect(screen.queryByText(/assistant replies and/)).toBeNull();
  });
});
