import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReplyComposer } from "@/components/conversations/reply-composer";
import { actionHref, ActionQueue } from "@/components/dashboard/action-queue";
import { heatLevel, MissedHoursCard } from "@/components/dashboard/missed-hours";
import { RevenueCard } from "@/components/dashboard/revenue-card";
import type { ActionItem, Conversation } from "@/lib/api/types";

const apiFetch = vi.fn();
const mutate = vi.fn();
const toast = vi.fn();
const state = vi.hoisted(() => ({
  actions: { data: undefined as unknown, error: undefined as unknown, isLoading: false },
  revenue: { data: undefined as unknown, error: undefined as unknown, isLoading: false },
  hours: { data: undefined as unknown, error: undefined as unknown, isLoading: false },
}));

vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate }) }));
vi.mock("@/components/ui/toast", () => ({ useToast: () => toast }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  apiFetch: (...a: unknown[]) => apiFetch(...a),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "Something went wrong"),
}));
vi.mock("@/lib/api/hooks", () => ({
  useActions: () => ({ ...state.actions, mutate }),
  useRevenue: () => ({ ...state.revenue, mutate }),
  useMissedHours: () => ({ ...state.hours, mutate }),
}));

const item = (over: Partial<ActionItem>): ActionItem => ({
  kind: "needs_person", priority: 80, title: "Rahul is waiting for a person", detail: "Waiting 2 h.",
  since: new Date(Date.now() - 2 * 3_600_000).toISOString(), lead_id: "L1", conversation_id: "C1", appointment_id: null, ...over,
});

beforeEach(() => {
  apiFetch.mockReset().mockResolvedValue({});
  mutate.mockReset();
  toast.mockReset();
  state.actions = { data: undefined, error: undefined, isLoading: false };
  state.revenue = { data: undefined, error: undefined, isLoading: false };
  state.hours = { data: undefined, error: undefined, isLoading: false };
});

describe("do this now", () => {
  it("says so plainly when nothing needs the owner", () => {
    state.actions.data = { total: 0, items: [] };
    render(<ActionQueue />);
    expect(screen.getByTestId("actions-empty")).toHaveTextContent("all caught up");
  });

  it("lists items in the order the server ranked them, each linking to where to act", () => {
    state.actions.data = {
      total: 3,
      items: [
        item({ kind: "urgent", title: "Urgent: Uma" }),
        item({ kind: "approve_booking", title: "Approve the visit for Anil", conversation_id: "C2", appointment_id: "A1" }),
        item({ kind: "gone_quiet", title: "Quinn has not replied", detail: "No answer for 30 h.", lead_id: "L9", conversation_id: null }),
      ],
    };
    render(<ActionQueue />);
    const rows = screen.getAllByRole("listitem");
    expect(rows.map((r) => r.getAttribute("data-testid"))).toEqual(["action-urgent", "action-approve_booking", "action-gone_quiet"]);
    expect(within(rows[0]).getByRole("link", { name: "Open chat" })).toHaveAttribute("href", "/conversations/C1");
    expect(within(rows[1]).getByRole("link", { name: "Review" })).toHaveAttribute("href", "/appointments");
    expect(within(rows[2]).getByRole("link", { name: "Open chat" })).toHaveAttribute("href", "/leads/L9"); // no chat: the lead
  });

  it("chooses the destination from what the item has", () => {
    expect(actionHref(item({ kind: "approve_booking" }))).toBe("/appointments");
    expect(actionHref(item({ conversation_id: null, lead_id: null }))).toBe("/leads");
  });

  it("is honest that more need attention than are shown", () => {
    state.actions.data = { total: 10, items: [item({})] };
    render(<ActionQueue />);
    expect(screen.getByText(/9 more need attention/)).toBeInTheDocument();
  });

  it("closes a silent lead only after confirming, then refreshes the list", async () => {
    state.actions.data = { total: 1, items: [item({ kind: "gone_quiet", title: "Quinn has not replied", lead_id: "L9" })] };
    render(<ActionQueue />);
    // First click shows inline confirmation — nothing sent yet
    fireEvent.click(screen.getByRole("button", { name: "Close lead" }));
    expect(apiFetch).not.toHaveBeenCalled();
    // Decline resets the state
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    // Second attempt: open confirmation, then confirm
    fireEvent.click(screen.getByRole("button", { name: "Close lead" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/leads/L9", { method: "PATCH", body: { status: "unresponsive" } }));
    await waitFor(() => expect(mutate).toHaveBeenCalled());
  });

  it("shows a failure to close the lead instead of hiding it", async () => {
    state.actions.data = { total: 1, items: [item({ kind: "gone_quiet", lead_id: "L9" })] };
    apiFetch.mockRejectedValueOnce(new Error("Lead not found"));
    render(<ActionQueue />);
    // Go through inline confirmation
    fireEvent.click(screen.getByRole("button", { name: "Close lead" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Lead not found")).toBeInTheDocument();
  });

  it("does not let a failed request break the dashboard", () => {
    state.actions.error = new Error("boom");
    render(<ActionQueue />);
    expect(screen.getByText(/Do this now/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again|retry/i })).toBeInTheDocument();
  });
});

describe("revenue recovered", () => {
  const base = { days: 30, currency: "INR", missed_call_leads: 12, booked: 3, completed: 2 };

  it("shows no rupee figure until a job value is set, and asks for it", () => {
    state.revenue.data = { ...base, average_job_value_paise: null, estimated_paise: null, confirmed_paise: null };
    render(<RevenueCard />);
    expect(screen.queryByTestId("revenue-estimated")).toBeNull();
    expect(screen.getByRole("link", { name: /Set it in Settings/ })).toHaveAttribute("href", "/settings");
    expect(screen.getByText(/12 customers came from missed calls; 3 booked, 2 completed/)).toBeInTheDocument();
  });

  it("labels the number an estimate and separates what is confirmed", () => {
    state.revenue.data = { ...base, average_job_value_paise: 150_000, estimated_paise: 750_000, confirmed_paise: 300_000 };
    render(<RevenueCard />);
    expect(screen.getByTestId("revenue-estimated")).toHaveTextContent("₹7,500");
    expect(screen.getByText(/estimated, from 5 booked or completed jobs/)).toBeInTheDocument();
    expect(screen.getByTestId("revenue-confirmed")).toHaveTextContent("₹3,000 confirmed from 2 completed jobs");
    expect(screen.getByTestId("revenue-confirmed")).toHaveTextContent("Bookings can still fall through");
  });

  it("does not show a hollow rupee zero when nothing has been booked yet", () => {
    state.revenue.data = { ...base, booked: 0, completed: 0, average_job_value_paise: 150_000, estimated_paise: 0, confirmed_paise: 0 };
    render(<RevenueCard />);
    expect(screen.queryByTestId("revenue-estimated")).toBeNull();
    expect(screen.getByTestId("revenue-none-yet")).toHaveTextContent("No booked or completed jobs from missed calls yet");
  });

  it("speaks in the singular for one job", () => {
    state.revenue.data = { ...base, booked: 1, completed: 0, missed_call_leads: 1, average_job_value_paise: 100_000, estimated_paise: 100_000, confirmed_paise: 0 };
    render(<RevenueCard />);
    expect(screen.getByText(/from 1 booked or completed job$/)).toBeInTheDocument();
  });
});

describe("missed-call heatmap", () => {
  const grid = Array.from({ length: 7 }, () => Array(24).fill(0) as number[]);
  grid[5][10] = 4;
  grid[5][11] = 1;
  grid[1][14] = 2;
  const data = {
    days: 30, timezone: "Asia/Kolkata", total: 7, outside_hours: 5, grid,
    busiest: { weekday: 5, day: "Saturday", start_hour: 10, count: 5 },
    suggestion: "71% of your missed calls (5 of 7) come Saturday 10:00-12:00. You are closed then.",
  };

  it("scales colour from none to the busiest hour", () => {
    expect([0, 1, 2, 4].map((c) => heatLevel(c, 4))).toEqual([0, 1, 2, 4]);
    expect(heatLevel(0, 0)).toBe(0);
    expect(heatLevel(1, 100)).toBe(1); // a single call is never invisible
    expect(heatLevel(100, 100)).toBe(4);
  });

  it("renders every hour as an accessible table cell and states the suggestion", () => {
    state.hours.data = data;
    render(<MissedHoursCard />);
    expect(screen.getByTestId("missed-hours-suggestion")).toHaveTextContent("Saturday 10:00-12:00");
    const table = screen.getByRole("table", { name: "Missed calls by weekday and hour" });
    expect(within(table).getAllByRole("row")).toHaveLength(8); // header + 7 days
    expect(within(table).getAllByRole("cell")).toHaveLength(7 * 24);
    expect(within(table).getByTitle("Saturday 10:00: 4 missed calls")).toHaveTextContent("4");
    expect(within(table).getByTitle("Tuesday 14:00: 2 missed calls")).toBeInTheDocument();
    expect(within(table).getByTitle("Sunday 03:00: 0 missed calls")).toBeInTheDocument();
    expect(screen.getByText(/7 missed calls, 5 outside your working hours/)).toBeInTheDocument();
    expect(screen.getByText(/in Asia\/Kolkata time/)).toBeInTheDocument();
  });

  it("says when there is nothing yet and omits the outside-hours claim when hours are unknown", () => {
    state.hours.data = { ...data, total: 0, suggestion: null, busiest: null };
    const { unmount } = render(<MissedHoursCard />);
    expect(screen.getByText(/No missed calls in this period yet/)).toBeInTheDocument();
    unmount();
    state.hours.data = { ...data, outside_hours: null, suggestion: null };
    render(<MissedHoursCard />);
    expect(screen.queryByText(/outside your working hours/)).toBeNull();
    expect(screen.queryByTestId("missed-hours-suggestion")).toBeNull();
  });
});

describe("replying from the app", () => {
  const conversation = { id: "C1", ai_enabled: true, needs_human: true } as unknown as Conversation;
  const box = () => screen.getByRole("textbox", { name: "Your reply" }) as HTMLTextAreaElement;

  it("puts a suggestion in the box for editing and sends nothing", async () => {
    apiFetch.mockResolvedValueOnce({ draft: "Hi Rahul, the team will call you soon.", sent: false });
    render(<ReplyComposer conversation={conversation} />);
    fireEvent.click(screen.getByRole("button", { name: /Suggest a reply/ }));
    await waitFor(() => expect(box().value).toBe("Hi Rahul, the team will call you soon."));
    expect(apiFetch).toHaveBeenCalledTimes(1);
    expect(apiFetch).toHaveBeenCalledWith("/conversations/C1/suggest-reply", { method: "POST" });
    expect(screen.getByText(/nothing has been sent yet/)).toBeInTheDocument();
    fireEvent.change(box(), { target: { value: "Hi Rahul, we will call at 5." } }); // the owner edits it
    expect(box().value).toBe("Hi Rahul, we will call at 5.");
  });

  it("sends the trimmed text, then clears the box and refreshes", async () => {
    render(<ReplyComposer conversation={conversation} />);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled(); // nothing to send
    fireEvent.change(box(), { target: { value: "   On our way  " } });
    fireEvent.click(send);
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/conversations/C1/reply", { method: "POST", body: { body: "On our way" } }));
    await waitFor(() => expect(box().value).toBe(""));
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ title: "Reply queued" }));
    expect(mutate).toHaveBeenCalled();
  });

  it("warns that sending takes over while the assistant is on, and not once the person is in charge", () => {
    const { unmount } = render(<ReplyComposer conversation={conversation} />);
    expect(screen.getByText(/takes over this chat/)).toBeInTheDocument();
    unmount();
    render(<ReplyComposer conversation={{ ...conversation, ai_enabled: false } as Conversation} />);
    expect(screen.queryByText(/takes over this chat/)).toBeNull();
  });

  it("keeps the owner's text and explains a failed send or a refused suggestion", async () => {
    apiFetch.mockRejectedValueOnce(new Error("This customer asked not to be messaged."));
    render(<ReplyComposer conversation={conversation} />);
    fireEvent.change(box(), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("This customer asked not to be messaged.")).toBeInTheDocument();
    expect(box().value).toBe("Hello"); // nothing was lost

    apiFetch.mockRejectedValueOnce(new Error("Your plan has no assistant replies left"));
    // box has "Hello" so clicking Suggest shows inline overwrite confirmation; confirm with "Yes, replace"
    fireEvent.click(screen.getByRole("button", { name: /Suggest a reply/ }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, replace" }));
    expect(await screen.findByText(/no assistant replies left/)).toBeInTheDocument();
    expect(box().value).toBe("Hello");
  });

  it("asks before replacing what the owner already typed", async () => {
    render(<ReplyComposer conversation={conversation} />);
    fireEvent.change(box(), { target: { value: "My own words" } });
    fireEvent.click(screen.getByRole("button", { name: /Suggest a reply/ }));
    // Inline confirmation appears instead of window.confirm
    expect(screen.getByText("Replace your draft?")).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(box().value).toBe("My own words");
  });
});
