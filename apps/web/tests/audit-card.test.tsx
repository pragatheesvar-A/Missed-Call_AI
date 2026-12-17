import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AUDIT_LABELS, AuditCard } from "@/components/settings/audit-card";

const state = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown, isLoading: false }));
vi.mock("@/lib/api/hooks", () => ({ useAudit: () => ({ ...state, mutate: vi.fn() }) }));

beforeEach(() => {
  state.data = undefined;
  state.error = undefined;
  state.isLoading = false;
});

describe("AuditCard", () => {
  it("lists who did what in plain words, with field names but no values", () => {
    state.data = {
      total: 2, limit: 20, offset: 0,
      items: [
        { id: "1", action: "settings.updated", actor_role: "owner", actor_user_id: "u", target_type: "settings", target_id: null, metadata: { fields: ["ai_enabled", "service_area"] }, created_at: "2026-09-21T10:00:00Z" },
        { id: "2", action: "something.new", actor_role: null, actor_user_id: null, target_type: null, target_id: null, metadata: {}, created_at: "2026-09-21T09:00:00Z" },
      ],
    };
    render(<AuditCard />);
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Changed settings");
    expect(items[0]).toHaveTextContent("owner");
    expect(items[0]).toHaveTextContent("ai_enabled, service_area");
    expect(items[1]).toHaveTextContent("something.new"); // an action without wording is shown as it is, not hidden
    expect(items[1]).toHaveTextContent("someone");
  });

  it("has wording for every action the server records", () => {
    for (const action of ["settings.updated", "business.updated", "billing.checkout_started", "billing.plan_change_requested", "billing.cancellation_requested", "whatsapp.channel_saved", "whatsapp.channel_removed", "telephony.number_saved", "telephony.number_removed", "telephony.consent_confirmed", "telephony.consent_withdrawn", "privacy.customer_erased"]) {
      expect(AUDIT_LABELS[action]).toBeTruthy();
    }
  });

  it("says when nothing has been recorded and shows an error state instead of crashing", () => {
    state.data = { total: 0, items: [], limit: 20, offset: 0 };
    const { unmount } = render(<AuditCard />);
    expect(screen.getByText("Nothing recorded yet")).toBeInTheDocument();
    unmount();
    state.data = undefined;
    state.error = new Error("boom");
    render(<AuditCard />);
    expect(screen.getByText("Activity log")).toBeInTheDocument();
  });
});
