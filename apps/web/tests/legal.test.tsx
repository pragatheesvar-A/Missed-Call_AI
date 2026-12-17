import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import PrivacyPage from "@/app/privacy/page";
import TermsPage from "@/app/terms/page";
import { isPublicPath } from "@/lib/supabase/proxy";

vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

describe("legal pages", () => {
  it("terms cover payment, cancellation and the AI, and state no price", () => {
    const { container } = render(<TermsPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Terms of service" })).toBeTruthy();
    for (const t of ["Free trial, payment and cancellation", "The AI assistant", "Razorpay"]) expect(container.textContent).toContain(t);
    expect(container.textContent).not.toMatch(/₹\s*\d/);
  });

  it("privacy names the processors and how to have data deleted", () => {
    const { container } = render(<PrivacyPage />);
    for (const t of ["Supabase", "Anthropic", "Razorpay", "erase a customer"]) expect(container.textContent).toContain(t);
  });

  it("both are reachable without signing in", () => {
    expect(isPublicPath("/terms")).toBe(true);
    expect(isPublicPath("/privacy")).toBe(true);
    expect(isPublicPath("/billing")).toBe(false);
  });
});
