import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { RecoveryFlow } from "@/components/dashboard/recovery-flow";
import { Pill, ScoreRing, Segmented, initials } from "@/components/ui/data";
import { Drawer } from "@/components/ui/drawer";
import { ErrorState, Input } from "@/components/ui/primitives";
import { ToastProvider, useToast } from "@/components/ui/toast";
import { ApiError } from "@/lib/api/client";

describe("Drawer", () => {
  it("shows its title and content, and closes from the close button", () => {
    const onClose = vi.fn();
    render(<Drawer open onClose={onClose} title="Rahul Kumar" subtitle="Missed 10:42"><p>details</p></Drawer>);
    expect(screen.getByRole("heading", { name: "Rahul Kumar" })).toBeInTheDocument();
    expect(screen.getByText("details")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("renders no content while closed", () => {
    render(<Drawer open={false} onClose={() => {}} title="Hidden"><p>secret</p></Drawer>);
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });
});

describe("Segmented tabs", () => {
  it("marks the selected tab and reports changes", () => {
    function Harness() {
      const [v, setV] = useState<"a" | "b">("a");
      return <Segmented label="View" value={v} onChange={setV} options={[{ value: "a", label: "Alpha", count: 3 }, { value: "b", label: "Beta" }]} />;
    }
    render(<Harness />);
    expect(screen.getByRole("tab", { name: /Alpha/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "Beta" }));
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /Alpha/ })).toHaveAttribute("aria-selected", "false");
  });
});

describe("status and score", () => {
  it("always prints the score as text and clamps it to 0-100", () => {
    const { rerender } = render(<ScoreRing score={92} />);
    expect(screen.getByRole("img", { name: "Lead score 92 out of 100" })).toHaveTextContent("92");
    rerender(<ScoreRing score={250} />);
    expect(screen.getByRole("img", { name: "Lead score 100 out of 100" })).toBeInTheDocument();
    rerender(<ScoreRing score={null} />);
    expect(screen.getByRole("img", { name: "Lead score 0 out of 100" })).toBeInTheDocument();
  });

  it("a pill carries its meaning as text, not colour alone", () => {
    render(<Pill tone="success">Qualified</Pill>);
    expect(screen.getByText("Qualified")).toBeInTheDocument();
  });

  it("makes avatar initials from names, phones and blanks", () => {
    expect(initials("Rahul Kumar")).toBe("RK");
    expect(initials("Priya")).toBe("P");
    expect(initials("+91 98765 43210")).toBe("#");
    expect(initials("   ")).toBe("?");
  });
});

describe("recovery flow", () => {
  it("shows a real count and share for every stage", () => {
    render(
      <RecoveryFlow
        steps={[
          { key: "missed", label: "Missed", count: 10 },
          { key: "followed_up", label: "Followed", count: 8 },
          { key: "replied", label: "Replied", count: 5 },
          { key: "qualified", label: "Qualified", count: 2 },
          { key: "booked", label: "Booked", count: 0 },
        ]}
      />,
    );
    const flow = screen.getByRole("list", { name: "Lead recovery flow" });
    expect(flow).toHaveTextContent("10");
    expect(flow).toHaveTextContent("80% of missed calls");
    expect(flow).toHaveTextContent("50% of missed calls");
    expect(flow).toHaveTextContent("0% of missed calls");
  });
});

describe("controls and errors", () => {
  it("a control fills its container unless given a plain width", () => {
    render(<><Input aria-label="a" /><Input aria-label="b" className="w-40" /></>);
    expect(screen.getByLabelText("a").className).toContain("w-full");
    expect(screen.getByLabelText("b").className).not.toContain("w-full");
  });

  it("never shows a server fault's technical message to the user", () => {
    render(<ErrorState error={new ApiError(500, "internal_error", "psycopg2 OperationalError: connection refused")} onRetry={() => {}} />);
    expect(screen.queryByText(/psycopg2/)).not.toBeInTheDocument();
    expect(screen.getByText(/Your customer data is safe/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("does show a message written for the user (a 4xx)", () => {
    render(<ErrorState error={new ApiError(403, "forbidden", "Only owners can do this")} />);
    expect(screen.getByText("Only owners can do this")).toBeInTheDocument();
  });
});

describe("toasts", () => {
  it("announces a message and can be dismissed", () => {
    function Fire() {
      const toast = useToast();
      return <button onClick={() => toast({ title: "Appointment booked" })}>fire</button>;
    }
    render(<ToastProvider><Fire /></ToastProvider>);
    fireEvent.click(screen.getByText("fire"));
    expect(screen.getByRole("status")).toHaveTextContent("Appointment booked");
    act(() => fireEvent.click(screen.getByRole("button", { name: "Dismiss" })));
    expect(screen.queryByText("Appointment booked")).not.toBeInTheDocument();
  });
});
