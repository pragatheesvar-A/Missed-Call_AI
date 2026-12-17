import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SignupPage from "@/app/(auth)/signup/page";
import VerifyPage from "@/app/(auth)/verify/page";

const push = vi.fn();
const replace = vi.fn();
const signUp = vi.fn();
const verifyOtp = vi.fn();
const resend = vi.fn();
let search = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => search,
}));
vi.mock("next/link", () => ({ default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => <a href={href} className={className}>{children}</a> }));
vi.mock("@/lib/supabase/client", () => ({
  getSupabaseBrowser: () => ({ auth: { signUp, verifyOtp, resend } }),
}));

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  signUp.mockReset();
  verifyOtp.mockReset();
  resend.mockReset();
  sessionStorage.clear();
});
afterEach(() => vi.useRealTimers());

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

function toAccountStep() {
  render(<SignupPage />);
  type("Business name", "CoolAir Services");
  fireEvent.change(screen.getByLabelText("Business type"), { target: { value: "plumbing" } });
  type("Phone number (optional)", "+919876543210");
  type("Service area (optional)", "Coimbatore");
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
}
function fillAccount(password = "GoodPassw0rd", confirm = password) {
  type("Owner name", "Asha");
  type("Email", "asha@example.com");
  type("Password", password);
  type("Confirm password", confirm);
  fireEvent.click(screen.getByRole("button", { name: "Create My AI Receptionist" }));
}

describe("signup", () => {
  it("starts with the business, offers the five business types, and shows where the owner is", () => {
    render(<SignupPage />);
    expect(screen.getByRole("heading", { name: "Create your AI receptionist" })).toBeInTheDocument();
    expect(screen.getByText("Step 1 of 5:")).toBeInTheDocument();
    const options = [...(screen.getByLabelText("Business type") as HTMLSelectElement).options].map((o) => o.text);
    expect(options).toEqual(["AC Service", "Plumber", "Electrician", "Appliance Repair", "Other"]);
  });

  it("requires a business name and a valid phone before moving on", () => {
    render(<SignupPage />);
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter your business name.");
    type("Business name", "CoolAir");
    type("Phone number (optional)", "98765");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/international format/);
  });

  it("refuses mismatched and weak passwords without calling the auth server", () => {
    toAccountStep();
    fillAccount("GoodPassw0rd", "GoodPassw0rX");
    expect(screen.getByText("The two passwords do not match.")).toBeInTheDocument();
    fillAccount("short");
    expect(screen.getByText(/at least 10/)).toBeInTheDocument();
    expect(signUp).not.toHaveBeenCalled();
  });

  it("creates the account with the business details and goes to the code screen", async () => {
    signUp.mockResolvedValue({ data: { session: null }, error: null });
    toAccountStep();
    fillAccount();
    await waitFor(() => expect(push).toHaveBeenCalledWith(expect.stringMatching(/^\/verify\?email=asha%40example\.com&sent=\d{13}$/)));
    expect(signUp).toHaveBeenCalledWith({
      email: "asha@example.com",
      password: "GoodPassw0rd",
      options: { data: { full_name: "Asha", business_name: "CoolAir Services", industry: "plumbing", business_phone: "+919876543210", service_area: "Coimbatore" } },
    });
  });

  it("points an already registered email to sign in or reset", async () => {
    signUp.mockResolvedValue({ data: {}, error: { status: 422, code: "user_already_exists", message: "User already registered" } });
    toAccountStep();
    fillAccount();
    expect(await screen.findByRole("alert")).toHaveTextContent("Email is already registered.");
    expect(screen.getByRole("link", { name: "Reset password" })).toHaveAttribute("href", "/forgot-password");
  });

  it("remembers the business details (never the password) for 'Change email'", () => {
    toAccountStep();
    type("Password", "GoodPassw0rd");
    const saved = sessionStorage.getItem("mc.signup.draft") ?? "";
    expect(saved).toContain("CoolAir Services");
    expect(saved).not.toContain("GoodPassw0rd");
  });
});

describe("verify email", () => {
  const renderVerify = (sent: string | null = String(Date.now())) => {
    search = new URLSearchParams({ email: "asha@example.com", ...(sent ? { sent } : {}) });
    render(<VerifyPage />);
  };
  const enter = (code: string) => fireEvent.paste(screen.getAllByRole("textbox")[0], { clipboardData: { getData: () => code } });
  const wrongCode = { error: { status: 403, code: "otp_expired", message: "Token has expired or is invalid" } };

  it("shows the masked address, focuses the first box and counts down to resend", () => {
    renderVerify();
    expect(screen.getByRole("heading", { name: "Check your email" })).toBeInTheDocument();
    expect(screen.getByTestId("masked-email")).toHaveTextContent("a***@example.com");
    expect(screen.getAllByRole("textbox")[0]).toHaveFocus();
    expect(screen.getByRole("button", { name: /Resend available in 01:00/ })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Change email" })).toHaveAttribute("href", "/signup");
  });

  it("calls a mistyped code incorrect, not expired", async () => {
    verifyOtp.mockResolvedValue(wrongCode);
    renderVerify();
    enter("111111");
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect verification code");
    expect(screen.getByRole("alert")).not.toHaveTextContent(/expired/i);
  });

  it("locks after five wrong codes until a new code is requested", async () => {
    verifyOtp.mockResolvedValue(wrongCode);
    renderVerify();
    for (let i = 0; i < 5; i++) {
      enter("111111");
      await waitFor(() => expect(verifyOtp).toHaveBeenCalledTimes(i + 1));
    }
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts. Request a new code to try again.");
    expect(screen.getAllByRole("textbox")[0]).toBeDisabled();
  });

  it("does not count a network failure as a wrong code", async () => {
    verifyOtp.mockRejectedValue(new TypeError("Failed to fetch"));
    renderVerify();
    enter("111111");
    expect(await screen.findByRole("alert")).toHaveTextContent(/Could not reach the verification service/);
  });

  it("verifies the right code and continues to setup", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    verifyOtp.mockResolvedValue({ error: null });
    renderVerify();
    enter("123456");
    await waitFor(() => expect(screen.getByTestId("verified")).toHaveTextContent("Email verified"));
    expect(verifyOtp).toHaveBeenCalledWith({ email: "asha@example.com", token: "123456", type: "signup" });
    await act(async () => { vi.advanceTimersByTime(1000); });
    expect(replace).toHaveBeenCalledWith("/onboarding");
  });

  it("resends once the cooldown is over and restarts it", async () => {
    resend.mockResolvedValue({ error: null });
    renderVerify(null);
    fireEvent.click(screen.getByRole("button", { name: "Resend code" }));
    expect(await screen.findByText("Verification code sent. Older codes no longer work.")).toBeInTheDocument();
    expect(resend).toHaveBeenCalledWith({ type: "signup", email: "asha@example.com" });
    expect(screen.getByRole("button", { name: /Resend available in/ })).toBeDisabled();
  });

  it("only links the local test inbox when that setting exists", () => {
    renderVerify();
    expect(screen.queryByTestId("dev-inbox")).not.toBeInTheDocument();
  });
});
