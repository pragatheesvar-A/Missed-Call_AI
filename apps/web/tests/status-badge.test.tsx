import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AiOutcomeBadge, StatusBadge, VoiceCallStatusBadge } from "@/components/ui/status-badge";
import { AI_OUTCOME_LABELS, LEAD_STATUSES, STATUS_LABELS, VOICE_CALL_STATUS_LABELS } from "@/lib/format";
import type { AiOutcome, VoiceCallStatus } from "@/lib/api/types";

describe("StatusBadge", () => {
  it.each(LEAD_STATUSES)("renders a label for %s", (status) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(STATUS_LABELS[status])).toBeInTheDocument();
  });
});

describe("VoiceCallStatusBadge", () => {
  it.each(Object.keys(VOICE_CALL_STATUS_LABELS) as VoiceCallStatus[])("renders a label for %s", (status) => {
    render(<VoiceCallStatusBadge status={status} />);
    expect(screen.getByText(VOICE_CALL_STATUS_LABELS[status])).toBeInTheDocument();
  });
});

describe("AiOutcomeBadge", () => {
  it.each(Object.keys(AI_OUTCOME_LABELS) as AiOutcome[])("renders a label for %s", (outcome) => {
    render(<AiOutcomeBadge outcome={outcome} />);
    expect(screen.getByText(AI_OUTCOME_LABELS[outcome])).toBeInTheDocument();
  });

  it("shows a dash instead of inventing an outcome when there is none", () => {
    render(<AiOutcomeBadge outcome={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});
