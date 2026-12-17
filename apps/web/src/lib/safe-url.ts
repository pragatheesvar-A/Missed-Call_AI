/**
 * A link that came from a payment provider (through our API) is only ever followed or shown if it is an
 * https URL. This keeps `javascript:`, `data:` and plain-http addresses out of an href or a redirect
 * even if a stored value were tampered with. Returns the normalised URL, or null.
 */
export function safeHttpsUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value.trim());
    return url.protocol === "https:" && url.hostname.includes(".") && !url.username && !url.password ? url.toString() : null;
  } catch {
    return null;
  }
}
