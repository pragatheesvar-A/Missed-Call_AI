import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { OtpInput } from "@/components/auth/otp-input";
import { formatAuthError, formatOtpError, isEmailNotConfirmed, maskEmail } from "@/lib/auth-errors";
import { cleanOtp, MIN_PASSWORD_LENGTH, passwordProblem } from "@/lib/validation";

describe("password rule", () => {
  it("matches the auth server: 10+ characters with lower, upper and a digit", () => {
    expect(MIN_PASSWORD_LENGTH).toBe(10);
    expect(passwordProblem("Short1a")).toMatch(/at least 10/);
    for (const weak of ["alllowercase123", "ALLUPPERCASE123", "NoDigitsHereAtAll"]) {
      expect(passwordProblem(weak)).toMatch(/mix of/);
    }
    expect(passwordProblem("GoodPassw0rd")).toBeNull();
  });
});

describe("one-time codes", () => {
  it("keeps digits only and at most six", () => {
    expect(cleanOtp("12 34-56 78")).toBe("123456");
    expect(cleanOtp("abc")).toBe("");
    expect(cleanOtp("१२३४५६")).toBe(""); // only ASCII digits
  });
});

function Harness({ onComplete }: { onComplete: (v: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <>
      <OtpInput value={value} onChange={setValue} onComplete={onComplete} />
      <output data-testid="value">{value}</output>
    </>
  );
}
const boxes = () => screen.getAllByRole("textbox") as HTMLInputElement[];

describe("OtpInput", () => {
  it("is one labelled group of six boxes with the one-time-code hint on the first", () => {
    render(<Harness onComplete={vi.fn()} />);
    expect(screen.getByRole("group", { name: "Six-digit verification code" })).toBeInTheDocument();
    expect(boxes()).toHaveLength(6);
    expect(boxes()[0]).toHaveAttribute("autocomplete", "one-time-code");
    expect(boxes()[0]).toHaveFocus(); // ready to type as soon as the page opens
  });

  it("moves along as digits are typed and reports the finished code once", () => {
    const done = vi.fn();
    render(<Harness onComplete={done} />);
    "123456".split("").forEach((d, i) => fireEvent.change(boxes()[i], { target: { value: d } }));
    expect(screen.getByTestId("value")).toHaveTextContent("123456");
    expect(done).toHaveBeenCalledTimes(1);
    expect(done).toHaveBeenCalledWith("123456");
  });

  it("ignores letters", () => {
    render(<Harness onComplete={vi.fn()} />);
    fireEvent.change(boxes()[0], { target: { value: "x" } });
    expect(screen.getByTestId("value")).toHaveTextContent("");
  });

  it("fills every box from a pasted code, ignoring spaces and dashes", () => {
    const done = vi.fn();
    render(<Harness onComplete={done} />);
    fireEvent.paste(boxes()[0], { clipboardData: { getData: () => " 482-915 " } });
    expect(screen.getByTestId("value")).toHaveTextContent("482915");
    expect(boxes().map((b) => b.value).join("")).toBe("482915");
    expect(done).toHaveBeenCalledWith("482915");
  });

  it("Backspace on an empty box steps back and clears the previous digit", () => {
    render(<Harness onComplete={vi.fn()} />);
    fireEvent.change(boxes()[0], { target: { value: "1" } });
    fireEvent.change(boxes()[1], { target: { value: "2" } });
    fireEvent.keyDown(boxes()[2], { key: "Backspace" });
    expect(screen.getByTestId("value")).toHaveTextContent("1");
    expect(boxes()[1]).toHaveFocus();
  });

  it("marks itself invalid and can be disabled while checking", () => {
    const { rerender } = render(<OtpInput value="12" onChange={vi.fn()} invalid disabled />);
    expect(boxes()[0]).toHaveAttribute("aria-invalid", "true");
    expect(boxes()[0]).toBeDisabled();
    rerender(<OtpInput value="12" onChange={vi.fn()} />);
    expect(boxes()[0]).not.toBeDisabled();
  });
});

describe("auth error wording", () => {
  it("sends an unverified account to the code screen and explains expiry, weak passwords and rate limits", () => {
    expect(isEmailNotConfirmed({ code: "email_not_confirmed" })).toBe(true);
    expect(isEmailNotConfirmed({ message: "Email not confirmed" })).toBe(true);
    expect(isEmailNotConfirmed({ status: 400, message: "Invalid login credentials" })).toBe(false);
    expect(formatAuthError({ code: "otp_expired", message: "Token has expired or is invalid" })).toMatch(/expired/);
    expect(formatAuthError({ code: "weak_password", status: 422 })).toMatch(/too weak/);
    expect(formatAuthError({ status: 429 })).toMatch(/Too many attempts/);
    expect(formatAuthError({ status: 400, message: "Invalid login credentials" })).toBe("Incorrect email or password.");
  });

  it("names the real problem and never echoes unknown internals", () => {
    expect(formatAuthError({ status: 422, code: "user_already_exists", message: "User already registered" })).toBe(
      "Email is already registered. Sign in instead, or reset your password.",
    );
    expect(formatAuthError({ message: "Failed to fetch" })).toMatch(/Authentication service is temporarily unavailable/);
    expect(formatAuthError({ status: 500, message: "pq: relation auth.users does not exist" })).toMatch(/temporarily unavailable/);
    expect(formatAuthError({ status: 418, message: "stack trace at gotrue/api.go:42" })).toBe("We could not complete that. Please try again.");
    expect(formatAuthError({ code: "session_not_found" })).toBe("Your session expired. Please sign in again.");
  });
});

describe("verification code errors", () => {
  // The auth server answers a wrong code and an expired one identically ("otp_expired").
  const serverSays = { status: 403, code: "otp_expired", message: "Token has expired or is invalid" };
  const LIFETIME = 10 * 60_000;
  const sent = 1_000_000;

  it("calls a code typed inside its lifetime incorrect, not expired", () => {
    expect(formatOtpError(serverSays, sent, LIFETIME, sent + 60_000)).toBe("Incorrect verification code. Check the latest email and try again.");
  });
  it("calls it expired once its lifetime has passed", () => {
    expect(formatOtpError(serverSays, sent, LIFETIME, sent + LIFETIME + 1)).toBe("Verification code expired. Request a new code.");
  });
  it("says both when it cannot know when the code was sent", () => {
    expect(formatOtpError(serverSays, null, LIFETIME)).toMatch(/incorrect or has expired/);
  });
  it("reports network failures and rate limits separately", () => {
    expect(formatOtpError({ message: "Failed to fetch" }, sent, LIFETIME)).toMatch(/Could not reach/);
    expect(formatOtpError({ status: 429 }, sent, LIFETIME)).toBe("Too many attempts. Try again later.");
  });
  it("masks the email it was sent to", () => {
    expect(maskEmail("asha@gmail.com")).toBe("a***@gmail.com");
    expect(maskEmail("ab@x.io")).toBe("a*@x.io");
    expect(maskEmail("not-an-email")).toBe("not-an-email");
  });
});
