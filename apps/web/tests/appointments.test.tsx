import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppointmentActions } from "@/components/appointments/appointment-actions";
import { AppointmentStatusBadge } from "@/components/appointments/appointment-status-badge";
import { BookingCard } from "@/components/appointments/booking-card";
import { CalendarCard } from "@/components/settings/calendar-card";
import AppointmentsPage from "@/app/(dashboard)/appointments/page";
import { APPOINTMENT_STATUSES, APPOINTMENT_STATUS_LABELS, formatInZone, isActiveAppointment } from "@/lib/format";
import type { Appointment } from "@/lib/api/types";

const apiFetch = vi.fn();
const hooks = vi.hoisted(() => ({
  calendar: { data: undefined as unknown, error: undefined as unknown, isLoading: false, mutate: vi.fn() },
  appointments: { data: undefined as unknown },
  availability: { data: undefined as unknown, error: undefined as unknown, isLoading: false, isValidating: false, mutate: vi.fn() },
}));

vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => <a href={href} className={className}>{children}</a> }));
vi.mock("@/lib/api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "error"),
}));
vi.mock("@/lib/api/hooks", () => ({
  APPOINTMENT_KEYS: ["/appointments"],
  useCalendarStatus: () => hooks.calendar,
  useAppointments: () => hooks.appointments,
  useAvailability: () => hooks.availability,
  useLead: () => ({ data: undefined }),
}));

const appointment = (over: Partial<Appointment> = {}): Appointment => ({
  id: "a1",
  lead_id: "l1",
  customer_name: "Asha",
  customer_phone: "+15550100001",
  service_type: "AC repair",
  address: "Indiranagar",
  starts_at: "2026-09-24T04:30:00Z",
  ends_at: "2026-09-24T05:30:00Z",
  timezone: "Asia/Kolkata",
  status: "confirmed",
  source: "ai",
  notes: null,
  cancelled_reason: null,
  calendar_synced: true,
  calendar_error: null,
  rescheduled_count: 0,
  confirmed_at: "2026-09-20T10:00:00Z",
  cancelled_at: null,
  created_at: "2026-09-20T09:00:00Z",
  ...over,
});

const connected = { connected: true, provider: "mock", status: "active", account_email: null, last_error: null, google_configured: false, mock_available: true, configured_provider: "mock" };
const disconnected = { ...connected, connected: false, provider: null, status: null };

beforeEach(() => {
  apiFetch.mockReset();
  hooks.calendar.data = connected;
  hooks.calendar.error = undefined;
  hooks.appointments.data = { items: [], total: 0, limit: 10, offset: 0 };
  hooks.availability.data = {
    timezone: "Asia/Kolkata",
    duration_minutes: 60,
    slots: [
      { start: "2026-09-24T04:30:00Z", end: "2026-09-24T05:30:00Z", label: "Thu 24 Sep, 10:00" },
      { start: "2026-09-24T06:30:00Z", end: "2026-09-24T07:30:00Z", label: "Thu 24 Sep, 12:00" },
    ],
  };
});

describe("formatting", () => {
  it("shows appointment times in the business time zone, not the browser's", () => {
    expect(formatInZone("2026-09-24T04:30:00Z", "Asia/Kolkata")).toContain("10:00");
    expect(formatInZone("2026-09-24T04:30:00Z", "America/New_York")).toContain("00:30");
  });
  it("does not crash on an unknown time zone", () => {
    expect(() => formatInZone("2026-09-24T04:30:00Z", "Not/AZone")).not.toThrow();
  });
  it.each(APPOINTMENT_STATUSES)("labels %s", (status) => {
    render(<AppointmentStatusBadge status={status} />);
    expect(screen.getByText(APPOINTMENT_STATUS_LABELS[status])).toBeInTheDocument();
  });
  it("treats only requested/pending/confirmed as active", () => {
    expect(APPOINTMENT_STATUSES.filter(isActiveAppointment)).toEqual(["requested", "pending", "confirmed"]);
  });
});

describe("BookingCard", () => {
  it("offers to book when a calendar is connected and shows backend slots", async () => {
    render(<BookingCard leadId="l1" canManage />);
    fireEvent.click(screen.getByRole("button", { name: "Book an appointment" }));
    expect(screen.getByRole("radio", { name: "Thu 24 Sep, 10:00" })).toBeInTheDocument();
    expect(screen.getByText(/Asia\/Kolkata/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Book this time" })).toBeDisabled();
  });

  it("books the chosen slot through the backend", async () => {
    apiFetch.mockResolvedValue(appointment());
    render(<BookingCard leadId="l1" canManage />);
    fireEvent.click(screen.getByRole("button", { name: "Book an appointment" }));
    fireEvent.click(screen.getByRole("radio", { name: "Thu 24 Sep, 12:00" }));
    fireEvent.click(screen.getByRole("button", { name: "Book this time" }));
    await waitFor(() =>
      expect(apiFetch).toHaveBeenCalledWith("/appointments", {
        method: "POST",
        body: { lead_id: "l1", starts_at: "2026-09-24T06:30:00Z" },
      }),
    );
  });

  it("shows the backend's error and does not claim success when booking fails", async () => {
    apiFetch.mockRejectedValue(new Error("That time was just taken. Please pick another."));
    render(<BookingCard leadId="l1" canManage />);
    fireEvent.click(screen.getByRole("button", { name: "Book an appointment" }));
    fireEvent.click(screen.getByRole("radio", { name: "Thu 24 Sep, 10:00" }));
    fireEvent.click(screen.getByRole("button", { name: "Book this time" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("just taken");
    expect(screen.queryByText(/Confirmed in the calendar/)).not.toBeInTheDocument();
  });

  it("asks for a calendar connection when none is connected", () => {
    hooks.calendar.data = disconnected;
    render(<BookingCard leadId="l1" canManage />);
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(screen.queryByRole("button", { name: "Book an appointment" })).not.toBeInTheDocument();
  });

  it("only says 'Confirmed in the calendar' when the calendar has confirmed", () => {
    hooks.appointments.data = { items: [appointment({ status: "confirmed", calendar_synced: true })], total: 1, limit: 10, offset: 0 };
    const { unmount } = render(<BookingCard leadId="l1" canManage />);
    expect(screen.getByTestId("appointment-note")).toHaveTextContent("Confirmed in the calendar.");
    expect(screen.getByTestId("appointment-time")).toHaveTextContent("10:00");
    unmount();

    hooks.appointments.data = { items: [appointment({ status: "pending", calendar_synced: false })], total: 1, limit: 10, offset: 0 };
    render(<BookingCard leadId="l1" canManage />);
    expect(screen.getByTestId("appointment-note")).toHaveTextContent("Waiting for the calendar to confirm.");
    expect(screen.getByTestId("appointment-note")).not.toHaveTextContent("Confirmed");
  });

  it("says the customer has not been told when a request awaits approval", () => {
    hooks.appointments.data = { items: [appointment({ status: "requested", calendar_synced: false })], total: 1, limit: 10, offset: 0 };
    render(<BookingCard leadId="l1" canManage />);
    expect(screen.getByTestId("appointment-note")).toHaveTextContent("customer has not been told");
    expect(screen.getByRole("button", { name: /Approve/ })).toBeInTheDocument();
  });
});

describe("AppointmentActions", () => {
  it("renders nothing for finished appointments or read-only viewers", () => {
    const { container, rerender } = render(<AppointmentActions appointment={appointment({ status: "cancelled" })} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<AppointmentActions appointment={appointment()} canManage={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("cancels with a reason and the notify choice", async () => {
    apiFetch.mockResolvedValue(appointment({ status: "cancelled" }));
    const onChanged = vi.fn();
    render(<AppointmentActions appointment={appointment()} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.change(screen.getByLabelText("Reason (optional)"), { target: { value: "customer called" } });
    fireEvent.click(screen.getByLabelText("Tell the customer"));
    fireEvent.click(screen.getByRole("button", { name: "Cancel appointment" }));
    await waitFor(() =>
      expect(apiFetch).toHaveBeenCalledWith("/appointments/a1/cancel", {
        method: "POST",
        body: { reason: "customer called", notify_customer: false },
      }),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("reschedules to the picked slot", async () => {
    apiFetch.mockResolvedValue(appointment());
    render(<AppointmentActions appointment={appointment()} />);
    fireEvent.click(screen.getByRole("button", { name: "Reschedule" }));
    fireEvent.click(screen.getByRole("radio", { name: "Thu 24 Sep, 12:00" }));
    fireEvent.click(screen.getByRole("button", { name: "Move appointment" }));
    await waitFor(() =>
      expect(apiFetch).toHaveBeenCalledWith("/appointments/a1/reschedule", {
        method: "POST",
        body: { starts_at: "2026-09-24T06:30:00Z" },
      }),
    );
  });

  it("approves a requested appointment", async () => {
    apiFetch.mockResolvedValue(appointment());
    render(<AppointmentActions appointment={appointment({ status: "requested" })} />);
    fireEvent.click(screen.getByRole("button", { name: /Approve/ }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/appointments/a1/confirm", { method: "POST", body: {} }));
  });

  it("shows a backend failure instead of pretending it worked", async () => {
    apiFetch.mockRejectedValue(new Error("Google Calendar is unavailable right now."));
    render(<AppointmentActions appointment={appointment({ status: "requested" })} />);
    fireEvent.click(screen.getByRole("button", { name: /Approve/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
  });
});

describe("AppointmentsPage", () => {
  const minutesFromNow = (m: number) => new Date(Date.now() + m * 60_000).toISOString();

  it("says how many requests await approval and flags the ones already in the past", () => {
    hooks.appointments.data = {
      items: [
        appointment({ id: "past", status: "requested", starts_at: minutesFromNow(-1), ends_at: minutesFromNow(59) }),
        appointment({ id: "soon", status: "requested", customer_name: "Ravi", starts_at: "2099-01-05T04:30:00Z", ends_at: "2099-01-05T05:30:00Z" }),
        appointment({ id: "done", status: "confirmed", customer_name: "Meena" }),
      ],
      total: 3,
      limit: 100,
      offset: 0,
    };
    render(<AppointmentsPage />);
    const banner = screen.getByTestId("awaiting-approval");
    expect(banner).toHaveTextContent("2 appointments waiting for your approval");
    expect(banner).toHaveTextContent("1 of them is already in the past");
    expect(screen.getByRole("button", { name: /Overdue request/ })).toBeInTheDocument();
  });

  it("opens the oldest waiting request from the banner", () => {
    hooks.appointments.data = {
      items: [appointment({ id: "past", status: "requested", starts_at: minutesFromNow(-1), ends_at: minutesFromNow(59) })],
      total: 1,
      limit: 100,
      offset: 0,
    };
    render(<AppointmentsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Review oldest" }));
    expect(screen.getByRole("button", { name: /Approve/ })).toBeInTheDocument();
  });

  it("shows no approval banner when nothing is waiting", () => {
    hooks.appointments.data = { items: [appointment({ status: "confirmed" })], total: 1, limit: 100, offset: 0 };
    render(<AppointmentsPage />);
    expect(screen.queryByTestId("awaiting-approval")).not.toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Colour key" })).toHaveTextContent("Awaiting approval");
  });
});

describe("CalendarCard", () => {
  it("connects the dev test calendar only when the server offers it", async () => {
    hooks.calendar.data = disconnected;
    apiFetch.mockResolvedValue(connected);
    render(<CalendarCard canEdit />);
    fireEvent.click(screen.getByRole("button", { name: "Connect test calendar" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/calendar/connect-mock", { method: "POST" }));
    expect(screen.queryByRole("button", { name: "Connect Google Calendar" })).not.toBeInTheDocument();
  });

  it("explains when Google is not configured on the server", () => {
    hooks.calendar.data = { ...disconnected, configured_provider: "google", mock_available: false, google_configured: false };
    render(<CalendarCard canEdit />);
    expect(screen.getByRole("button", { name: "Connect Google Calendar" })).toBeDisabled();
    expect(screen.getByText(/not configured on the server/)).toBeInTheDocument();
  });

  it("hides connection controls from non-admins", () => {
    hooks.calendar.data = disconnected;
    render(<CalendarCard canEdit={false} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText(/Only owners and admins/)).toBeInTheDocument();
  });

  it("disconnects", async () => {
    apiFetch.mockResolvedValue(undefined);
    render(<CalendarCard canEdit />);
    expect(screen.getByTestId("calendar-provider")).toHaveTextContent("Test calendar");
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/integrations/calendar", { method: "DELETE" }));
  });
});
