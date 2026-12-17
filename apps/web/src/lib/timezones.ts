const FALLBACK = ["UTC", "America/New_York", "America/Chicago", "America/Los_Angeles", "Europe/London", "Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Australia/Sydney"];

/** IANA timezone names; the API validates the same names server-side. */
export function getTimezones(current?: string): string[] {
  const supported =
    typeof Intl !== "undefined" && "supportedValuesOf" in Intl
      ? (Intl as unknown as { supportedValuesOf: (k: string) => string[] }).supportedValuesOf("timeZone")
      : FALLBACK;
  const all = new Set(["UTC", ...supported]);
  if (current) all.add(current);
  return [...all].sort();
}

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}
