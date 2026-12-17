import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EraseCustomerCard } from "@/components/leads/erase-customer-card";

const apiFetch = vi.fn();
const toast = vi.fn();
const replace = vi.fn();

vi.mock("@/lib/api/client", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  describeError: (e: unknown) => (e instanceof Error ? e.message : "error"),
}));
vi.mock("@/components/ui/toast", () => ({ useToast: () => toast }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

beforeEach(() => {
  apiFetch.mockReset();
  toast.mockReset();
  replace.mockReset();
});

describe("EraseCustomerCard", () => {
  it("keeps the erase button disabled until the exact phone number is typed", () => {
    render(<EraseCustomerCard customerId="c1" phone="+15550100001" />);
    const button = screen.getByRole("button", { name: /Erase this customer/ });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type .* to confirm/), { target: { value: "+1555010000" } });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type .* to confirm/), { target: { value: "+15550100001" } });
    expect(button).not.toBeDisabled();
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it("erases the customer and leaves the (now-deleted) lead page", async () => {
    apiFetch.mockResolvedValue({ leads: 1, conversations: 1, messages: 4, appointments: 1, calls: 2, notifications: 3 });
    render(<EraseCustomerCard customerId="c1" phone="+15550100001" />);
    fireEvent.change(screen.getByLabelText(/Type .* to confirm/), { target: { value: "+15550100001" } });
    fireEvent.click(screen.getByRole("button", { name: /Erase this customer/ }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/privacy/customers/c1", { method: "DELETE" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/leads"));
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ tone: "success", description: "12 records permanently deleted." }));
  });

  it("shows the backend's error and does not navigate away on failure", async () => {
    apiFetch.mockRejectedValue(new Error("Customer not found"));
    render(<EraseCustomerCard customerId="c1" phone="+15550100001" />);
    fireEvent.change(screen.getByLabelText(/Type .* to confirm/), { target: { value: "+15550100001" } });
    fireEvent.click(screen.getByRole("button", { name: /Erase this customer/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Customer not found");
    expect(replace).not.toHaveBeenCalled();
  });
});
