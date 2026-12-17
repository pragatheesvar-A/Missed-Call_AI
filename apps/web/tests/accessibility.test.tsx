import { render } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/(auth)/login/page";
import SignupPage from "@/app/(auth)/signup/page";
import AuthLayout from "@/app/(auth)/layout";
import ErrorPage from "@/app/error";
import NotFound from "@/app/not-found";
import { ErrorState, LoadingBlock } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api/client";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("@/lib/supabase/client", () => ({ getSupabaseBrowser: () => ({ auth: {} }) }));

/** Runs axe-core's rules on rendered markup. (Colour contrast needs a real browser layout engine, so it is not checked here.) */
async function violations(container: HTMLElement) {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  return results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" | ")}`);
}

describe("accessibility (axe-core)", () => {
  it("login form has labelled fields and no violations", async () => {
    const { container } = render(
      <AuthLayout>
        <LoginPage />
      </AuthLayout>,
    );
    expect(await violations(container)).toEqual([]);
  });

  it("signup form has no violations", async () => {
    const { container } = render(
      <AuthLayout>
        <SignupPage />
      </AuthLayout>,
    );
    expect(await violations(container)).toEqual([]);
  });

  it("error page announces itself and has no violations", async () => {
    const { container, getByRole } = render(<ErrorPage error={new Error("secret internals")} reset={() => {}} />);
    expect(getByRole("alert")).toBeInTheDocument();
    expect(container.textContent).not.toContain("secret internals"); // internals are never shown
    expect(await violations(container)).toEqual([]);
  });

  it("not-found page has no violations", async () => {
    const { container } = render(<NotFound />);
    expect(await violations(container)).toEqual([]);
  });

  it("loading and error states have no violations", async () => {
    const { container } = render(
      <>
        <LoadingBlock label="Loading…" />
        <ErrorState error={new ApiError(500, "internal_error", "Something went wrong")} onRetry={() => {}} />
      </>,
    );
    expect(await violations(container)).toEqual([]);
  });

  it("actually detects problems (control): an unlabelled input and an image without alt text", async () => {
    const { container } = render(
      <main>
        <input type="text" />
        {/* eslint-disable-next-line @next/next/no-img-element, jsx-a11y/alt-text */}
        <img src="/x.png" />
      </main>,
    );
    const found = await violations(container);
    expect(found.join(" ")).toMatch(/label/);
    expect(found.join(" ")).toMatch(/image-alt/);
  });
});
