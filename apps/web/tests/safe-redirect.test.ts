import { describe, expect, it } from "vitest";
import { safeNextPath } from "@/lib/safe-redirect";

describe("safeNextPath", () => {
  it("allows same-site paths", () => {
    expect(safeNextPath("/leads?status=new")).toBe("/leads?status=new");
  });
  it.each([
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "javascript:alert(1)",
    "",
    null,
    undefined,
  ])("rejects %s", (value) => {
    expect(safeNextPath(value as string | null | undefined)).toBe("/dashboard");
  });
});
