import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/(auth)/login/page";

const replace = vi.fn();
const signInWithPassword = vi.fn();

const push = vi.fn();
const resend = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push }),
}));

vi.mock("@/lib/supabase/client", () => ({
  getSupabaseBrowser: () => ({
    auth: { signInWithPassword, resend },
  }),
}));

function signIn(password = "secret123") {
  render(<LoginPage />);
  fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "owner1@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("login page", () => {
  beforeEach(() => {
    replace.mockReset();
    push.mockReset();
    resend.mockReset().mockResolvedValue({ error: null });
    signInWithPassword.mockReset();
  });

  it("says the auth service is unavailable when it cannot be reached, never the raw error", async () => {
    signInWithPassword.mockResolvedValue({ error: { message: "Failed to fetch" } });
    signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent(/Authentication service is temporarily unavailable/);
    expect(screen.queryByText("Failed to fetch")).not.toBeInTheDocument();
  });

  it("treats a thrown network error the same way", async () => {
    signInWithPassword.mockRejectedValue(new TypeError("Failed to fetch"));
    signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily unavailable/);
  });

  it("reports a wrong password plainly", async () => {
    signInWithPassword.mockResolvedValue({ error: { status: 400, code: "invalid_credentials", message: "Invalid login credentials" } });
    signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
  });

  it("sends an unverified account to the code screen with a fresh code", async () => {
    signInWithPassword.mockResolvedValue({ error: { status: 400, code: "email_not_confirmed", message: "Email not confirmed" } });
    signIn();
    await waitFor(() => expect(push).toHaveBeenCalledWith(expect.stringMatching(/^\/verify\?email=owner1%40example\.com&sent=\d{13}$/)));
    expect(resend).toHaveBeenCalledWith({ type: "signup", email: "owner1@example.com" });
  });

  it("welcomes the owner back and can reveal the password", () => {
    render(<LoginPage />);
    expect(screen.getByRole("heading", { name: "Welcome back." })).toBeInTheDocument();
    expect(screen.getByText("Your AI receptionist is ready.")).toBeInTheDocument();
    const field = screen.getByLabelText("Password");
    expect(field).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(field).toHaveAttribute("type", "text");
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/forgot-password");
    expect(screen.getByRole("link", { name: "Create a free account →" })).toHaveAttribute("href", "/signup");
  });
});
