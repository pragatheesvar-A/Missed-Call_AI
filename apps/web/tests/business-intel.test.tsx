import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BusinessCore, nodeRadius } from "@/components/dashboard/business-core";
import { InsightsCard } from "@/components/dashboard/insights-card";

const state = vi.hoisted(() => ({
  summary: { data: undefined as unknown, error: undefined as unknown, isLoading: false },
  live: "live" as "live" | "offline" | "connecting",
  events: [] as { id: string; table: string; type: string; at: number }[],
  reduced: false,
  requestedDays: [] as number[],
}));

vi.mock("@/lib/api/hooks", () => ({
  useBusinessSummary: (days: number) => {
    state.requestedDays.push(days);
    return { ...state.summary, mutate: vi.fn() };
  },
}));
vi.mock("@/hooks/use-realtime", () => ({ useLiveStatus: () => state.live, useLiveEvents: () => state.events }));
vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => state.reduced }));

const summary = (over: Record<string, unknown> = {}, interpretation: { text: string; basis: string[] }[] = []) => ({
  days: 7,
  timezone: "Asia/Kolkata",
  interpretation_source: "rules",
  interpretation,
  measured: {
    missed_calls: 12, followed_up: 11, replied: 7, qualified: 4, appointments: 3, open_hot_without_appointment: 2,
    top_service: "AC repair", top_service_count: 6, peak_customer_window: { start_hour: 10, messages: 9 }, avg_first_response_seconds: 14,
    ...over,
  },
});

beforeEach(() => {
  state.summary = { data: summary(), error: undefined, isLoading: false };
  state.live = "live";
  state.events = [];
  state.reduced = false;
  state.requestedDays = [];
});

describe("AI business core", () => {
  it("draws one node per measured count, with the real numbers", () => {
    render(<BusinessCore />);
    const values = Object.fromEntries(["missed", "followed", "replied", "qualified", "booked", "hot"].map((id) => [id, screen.getByTestId(`node-${id}`).getAttribute("data-value")]));
    expect(values).toEqual({ missed: "12", followed: "11", replied: "7", qualified: "4", booked: "3", hot: "2" });
    expect(screen.getByTestId("core-svg")).toHaveAttribute("aria-label", expect.stringContaining("Missed calls: 12"));
  });

  it("scales node size with the count and never lets a zero disappear", () => {
    expect(nodeRadius(0, 12)).toBe(13);
    expect(nodeRadius(12, 12)).toBe(28);
    expect(nodeRadius(3, 12)).toBeGreaterThan(nodeRadius(1, 12));
    expect(nodeRadius(5, 0)).toBe(13);
  });

  it("shows zeros, not made-up activity, when there is no data", () => {
    state.summary = { data: undefined, error: undefined, isLoading: true };
    render(<BusinessCore />);
    expect(screen.getByTestId("node-missed")).toHaveAttribute("data-value", "0");
    expect(screen.queryByTestId("pulse-missed")).toBeNull(); // nothing moves without a real event
  });

  it("sends a pulse along a line only for a real live event", () => {
    state.events = [{ id: "e1", table: "messages", type: "INSERT", at: 1 }];
    render(<BusinessCore />);
    expect(screen.getByTestId("pulse-replied")).toBeInTheDocument();
    expect(screen.queryByTestId("pulse-booked")).toBeNull();
  });

  it("does not animate at all when the person asked for reduced motion", () => {
    state.events = [{ id: "e1", table: "leads", type: "INSERT", at: 1 }];
    state.reduced = true;
    render(<BusinessCore />);
    expect(screen.queryByTestId("pulse-missed")).toBeNull();
    expect(screen.getByTestId("node-missed")).toBeInTheDocument(); // the still picture is intact
  });

  it("says plainly whether it is live, and offers the numbers as text for screen readers", () => {
    const { unmount } = render(<BusinessCore />);
    expect(screen.getByTestId("core-live")).toHaveTextContent("Live");
    unmount();
    state.live = "offline";
    render(<BusinessCore />);
    expect(screen.getByTestId("core-live")).toHaveTextContent("Not live");
    expect(screen.getByText("Hot, unbooked: 2", { selector: "li" })).toBeInTheDocument();
  });
});

describe("Business insight", () => {
  it("keeps the measured numbers and our reading apart, and labels each", () => {
    state.summary = { data: summary({}, [{ text: "7 of 12 missed-call customers wrote back (58%).", basis: ["replied", "missed_calls"] }]), error: undefined, isLoading: false };
    render(<InsightsCard />);
    const measured = screen.getByRole("region", { name: "Measured" });
    expect(within(measured).getByText("Missed calls").nextSibling).toHaveTextContent("12");
    expect(within(measured).getByText("First message after").nextSibling).toHaveTextContent("14s");
    const reading = screen.getByRole("region", { name: "Our reading of the numbers" });
    expect(within(reading).getByText(/7 of 12 missed-call customers wrote back/)).toBeInTheDocument();
    expect(within(reading).getByText(/adds no figures of its own/)).toBeInTheDocument();
    expect(within(measured).queryByText(/wrote back/)).toBeNull(); // no interpretation inside the measured block
  });

  it("says nothing is guessed when there is too little to read", () => {
    render(<InsightsCard />);
    expect(screen.getByTestId("no-reading")).toHaveTextContent("Nothing is guessed");
  });

  it("shows a dash for a figure that cannot be measured, not a zero", () => {
    state.summary = { data: summary({ avg_first_response_seconds: null }), error: undefined, isLoading: false };
    render(<InsightsCard />);
    expect(screen.getByText("First message after").nextSibling).toHaveTextContent("—");
  });

  it("asks the server for the period the person picks", () => {
    render(<InsightsCard />);
    expect(state.requestedDays.at(-1)).toBe(7);
    fireEvent.click(screen.getByRole("tab", { name: "30 days" }));
    expect(state.requestedDays.at(-1)).toBe(30);
    fireEvent.click(screen.getByRole("tab", { name: "24 h" }));
    expect(state.requestedDays.at(-1)).toBe(1);
  });

  it("shows an error state instead of crashing", () => {
    state.summary = { data: undefined, error: new Error("boom"), isLoading: false };
    render(<InsightsCard />);
    expect(screen.getByText("Business insight")).toBeInTheDocument();
  });
});
