import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { QualificationCard } from "@/components/leads/qualification-card";
import { StageBadge } from "@/components/ui/status-badge";
import { STAGES, STAGE_LABELS } from "@/lib/format";
import type { Lead } from "@/lib/api/types";

vi.mock("swr", () => ({ useSWRConfig: () => ({ mutate: vi.fn() }) }));
vi.mock("@/lib/api/client", () => ({ apiFetch: vi.fn(), describeError: () => "error" }));

const lead = {
  id: "l1",
  qualification_score: 83,
  qualification_state: "QUALIFIED",
  priority: "HOT",
  recommended_action: "book_appointment",
  priority_reason: "Score 83/100 is at least 80.",
  qualification_rules_version: "1.0",
  qualification_evaluated_at: "2026-09-20T10:00:00Z",
  qualification_reasons: [
    { code: "stage_qualified", kind: "stage", text: "All 5 visit details are on file and the score is 83/100 (minimum 70).", points: 0, max: 0 },
    { code: "phone_valid", kind: "met", text: "Valid phone number: yes", points: 10, max: 10 },
    { code: "customer_name", kind: "unmet", text: "Customer name: not provided yet", points: 0, max: 5 },
    { code: "service_area_match", kind: "not_applicable", text: "Location within the service area: the business has not set a service area", points: 0, max: 0 },
  ],
} as unknown as Lead;

describe("StageBadge", () => {
  it.each(STAGES)("renders %s", (stage) => {
    render(<StageBadge stage={stage} />);
    expect(screen.getByText(STAGE_LABELS[stage])).toBeInTheDocument();
  });
});

describe("QualificationCard", () => {
  it("shows the score, the stage and the explanation", () => {
    render(<QualificationCard lead={lead} />);
    expect(screen.getByTestId("qualification-score")).toHaveTextContent("83");
    expect(screen.getByText("Qualified")).toBeInTheDocument();
    expect(screen.getByText(/All 5 visit details are on file/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Qualification score" })).toHaveAttribute("aria-valuenow", "83");
  });

  it("lists every factor with its points, marking non-applicable ones", () => {
    render(<QualificationCard lead={lead} />);
    expect(screen.getByText("10/10")).toBeInTheDocument();
    expect(screen.getByText("0/5")).toBeInTheDocument();
    expect(screen.getByText("n/a")).toBeInTheDocument();
  });

  it("states that the score does not predict purchases", () => {
    render(<QualificationCard lead={lead} />);
    expect(screen.getByText(/does not predict whether the customer will buy/)).toBeInTheDocument();
  });

  it("shows the priority with the rule that decided it and the recommended next step", () => {
    render(<QualificationCard lead={lead} />);
    expect(screen.getByTestId("priority-badge")).toHaveAttribute("data-priority", "HOT");
    expect(screen.getByTestId("priority-badge")).toHaveAttribute("title", "Score 83/100 is at least 80.");
    expect(screen.getByTestId("recommended-action")).toHaveTextContent("Next step: Offer an appointment.");
  });
});
