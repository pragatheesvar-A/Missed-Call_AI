/** Mirrors the auth server's rule (supabase/config.toml): 10+ characters with lower case, upper case and a digit. */
export const MIN_PASSWORD_LENGTH = 10;

/** What is wrong with a password, in words, or null when it meets the rule. The server enforces it too. */
export function passwordProblem(password: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  if (!/[a-z]/.test(password) || !/[A-Z]/.test(password) || !/\d/.test(password)) {
    return "Use a mix of lower-case letters, upper-case letters and numbers.";
  }
  return null;
}

export const OTP_LENGTH = 6;
/** Keeps only digits, at most one code's worth. */
export const cleanOtp = (value: string): string => value.replace(/\D/g, "").slice(0, OTP_LENGTH);

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const E164 = /^\+[1-9][0-9]{6,14}$/;

export const isValidEmail = (value: string): boolean => EMAIL.test(value.trim());
export const isValidE164 = (value: string): boolean => E164.test(value.trim());

/** Empty/blank input becomes null so optional API fields can be cleared. */
export const blankToNull = (value: string): string | null => {
  const trimmed = value.trim();
  return trimmed === "" ? null : trimmed;
};

export const MAX_JOB_VALUE_RUPEES = 1_000_000;

/**
 * Rupees typed by a person -> paise for the API. Blank means "not set" (null). Anything that is not a
 * non-negative amount with at most two decimals, or is above the cap, is `"invalid"`.
 */
export function rupeesToPaise(input: string): number | null | "invalid" {
  const text = input.trim().replace(/,/g, "");
  if (text === "") return null;
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return "invalid";
  const rupees = Number(text);
  if (!Number.isFinite(rupees) || rupees > MAX_JOB_VALUE_RUPEES) return "invalid";
  return Math.round(rupees * 100);
}

/** Paise from the API -> the text shown in the input (no trailing zeros). */
export function paiseToRupees(paise: number | null): string {
  if (paise === null) return "";
  return paise % 100 === 0 ? String(paise / 100) : (paise / 100).toFixed(2);
}
