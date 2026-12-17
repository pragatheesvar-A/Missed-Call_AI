import { describe, expect, it } from "vitest";
import { blankToNull, isValidE164, isValidEmail, paiseToRupees, rupeesToPaise } from "@/lib/validation";

describe("validation", () => {
  it("validates E.164 numbers", () => {
    expect(isValidE164("+919876543210")).toBe(true);
    for (const bad of ["9876543210", "+0123456789", "+1 555 0100", "+12", ""]) {
      expect(isValidE164(bad)).toBe(false);
    }
  });
  it("validates emails loosely", () => {
    expect(isValidEmail("a@b.co")).toBe(true);
    for (const bad of ["a", "a@b", "a b@c.co", ""]) expect(isValidEmail(bad)).toBe(false);
  });
  it("turns blanks into null", () => {
    expect(blankToNull("  ")).toBeNull();
    expect(blankToNull(" x ")).toBe("x");
  });

  it("turns typed rupees into paise, blank into null, and refuses anything unclear", () => {
    expect(rupeesToPaise("1500")).toBe(150_000);
    expect(rupeesToPaise(" 1,500.50 ")).toBe(150_050);
    expect(rupeesToPaise("0")).toBe(0);
    expect(rupeesToPaise("0.29")).toBe(29); // no floating-point drift
    expect(rupeesToPaise("1000000")).toBe(100_000_000); // the cap itself is allowed
    expect(rupeesToPaise("  ")).toBeNull();
    for (const bad of ["-5", "12.345", "abc", "1e5", "₹500", "1000000.01", "1.", ".5"]) {
      expect(rupeesToPaise(bad)).toBe("invalid");
    }
  });

  it("shows stored paise the way a person would type them", () => {
    expect(paiseToRupees(null)).toBe("");
    expect(paiseToRupees(150_000)).toBe("1500");
    expect(paiseToRupees(150_050)).toBe("1500.50");
    expect(paiseToRupees(rupeesToPaise("799.9") as number)).toBe("799.90");
  });
});
