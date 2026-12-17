import { describe, expect, it } from "vitest";
import { formatPhone, leadName, timeAgo } from "@/lib/format";
import { safeHttpsUrl } from "@/lib/safe-url";

describe("formatPhone", () => {
  it("formats US and Indian numbers", () => {
    expect(formatPhone("+15550100123")).toBe("+1 (555) 010-0123");
    expect(formatPhone("+919876543210")).toBe("+91 98765 43210");
  });
  it("leaves unknown formats untouched", () => {
    expect(formatPhone("+4420791234567")).toBe("+4420791234567");
  });
});

describe("leadName", () => {
  const customer = { id: "c", phone: "+15550100123", name: null };
  it("prefers the lead's collected name, then the customer's, then the phone", () => {
    expect(leadName({ customer_name: "Priya", customer })).toBe("Priya");
    expect(leadName({ customer_name: null, customer: { ...customer, name: "Ravi" } })).toBe("Ravi");
    expect(leadName({ customer_name: null, customer })).toBe("+1 (555) 010-0123");
  });
});

describe("timeAgo", () => {
  const now = Date.parse("2026-09-20T12:00:00Z");
  it("buckets durations", () => {
    expect(timeAgo("2026-09-20T11:59:40Z", now)).toBe("just now");
    expect(timeAgo("2026-09-20T11:30:00Z", now)).toBe("30m ago");
    expect(timeAgo("2026-09-20T07:00:00Z", now)).toBe("5h ago");
    expect(timeAgo("2026-09-17T12:00:00Z", now)).toBe("3d ago");
  });
  it("handles missing values and clock skew", () => {
    expect(timeAgo(null, now)).toBe("—");
    expect(timeAgo("2026-09-20T12:05:00Z", now)).toBe("just now");
  });
});

describe("formatMoney", () => {
  it("shows whole rupees without decimals and keeps paise when there are any", async () => {
    const { formatMoney } = await import("@/lib/format");
    expect(formatMoney(299_900)).toBe("₹2,999");
    expect(formatMoney(999_900)).toBe("₹9,999");
    expect(formatMoney(129_950)).toBe("₹1,299.50");
    expect(formatMoney(0)).toBe("₹0");
  });
});


describe("safeHttpsUrl", () => {
  it("accepts only ordinary https links", () => {
    expect(safeHttpsUrl("https://rzp.io/i/abc123")).toBe("https://rzp.io/i/abc123");
    expect(safeHttpsUrl("  https://pay.example.com/x?y=1 ")).toBe("https://pay.example.com/x?y=1");
  });
  it("refuses script, data, plain-http, credentialed and unparseable values", () => {
    for (const bad of ["javascript:alert(1)", "data:text/html,<b>x</b>", "http://rzp.io/i/abc", "https://user:pw@rzp.io/", "https://localhost/", "//rzp.io/x", "not a url", "", null, undefined]) {
      expect(safeHttpsUrl(bad as string | null | undefined)).toBeNull();
    }
  });
});
