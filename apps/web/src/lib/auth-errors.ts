type AuthErrorLike = {
  status?: number;
  message?: string;
  code?: string;
};

/** The account exists but its email has not been verified yet. */
export const isEmailNotConfirmed = (error: AuthErrorLike | null | undefined): boolean =>
  error?.code === "email_not_confirmed" || /email not confirmed/i.test(error?.message ?? "");

/** The email is already registered (and verified): signing up again cannot work, signing in can. */
export const isAlreadyRegistered = (error: AuthErrorLike | null | undefined): boolean =>
  error?.code === "user_already_exists" || error?.code === "email_exists" || /already registered/i.test(error?.message ?? "");

export const isNetworkFailure = (error: AuthErrorLike | null | undefined): boolean =>
  /failed to fetch|networkerror|load failed|fetch failed/i.test(error?.message ?? "") || (error?.status === 0 && !error?.code);

export const isRateLimited = (error: AuthErrorLike | null | undefined): boolean =>
  error?.code === "over_email_send_rate_limit" || error?.code === "over_request_rate_limit" || error?.status === 429;

/** Plain, safe wording for an auth failure. Never echoes internals: unknown errors get a generic message. */
export function formatAuthError(error: AuthErrorLike | null | undefined): string {
  if (isNetworkFailure(error)) return "Authentication service is temporarily unavailable. Check your connection and try again.";
  if (isEmailNotConfirmed(error)) return "Your email is not verified yet. Enter the code we sent you.";
  if (isAlreadyRegistered(error)) return "Email is already registered. Sign in instead, or reset your password.";
  if (error?.code === "otp_expired") return "That code is incorrect or has expired. Request a new code.";
  if (error?.code === "weak_password") return "That password is too weak. Use 10+ characters with upper-case, lower-case and numbers.";
  if (isRateLimited(error)) return "Too many attempts. Please wait a minute and try again.";
  if (error?.code === "invalid_credentials" || error?.status === 400 || error?.status === 401) return "Incorrect email or password.";
  if (error?.code === "session_not_found" || error?.code === "refresh_token_not_found") return "Your session expired. Please sign in again.";
  if (error?.code === "signup_disabled") return "New sign-ups are closed right now.";
  if ((error?.status ?? 0) >= 500) return "Authentication service is temporarily unavailable. Please try again in a moment.";
  return "We could not complete that. Please try again.";
}

/**
 * The auth server answers a mistyped code and an expired one with the same error ("otp_expired"), so the screen
 * decides from when the code was sent: inside its lifetime the code was simply wrong.
 */
export function formatOtpError(
  error: AuthErrorLike | null | undefined,
  sentAt: number | null,
  lifetimeMs: number,
  now: number = Date.now(),
): string {
  if (isNetworkFailure(error)) return "Could not reach the verification service. Check your connection and try again.";
  if (isRateLimited(error)) return "Too many attempts. Try again later.";
  if (error?.code === "otp_expired" || error?.status === 403 || /expired|invalid/i.test(error?.message ?? "")) {
    if (sentAt !== null && now - sentAt < lifetimeMs) return "Incorrect verification code. Check the latest email and try again.";
    if (sentAt !== null) return "Verification code expired. Request a new code.";
    return "That code is incorrect or has expired. Check the latest email, or request a new code.";
  }
  return formatAuthError(error);
}

/** a***@gmail.com: enough to recognise the address, not to read it off a shared screen. */
export function maskEmail(email: string): string {
  const [local, domain] = email.split("@");
  if (!domain || !local) return email;
  return `${local[0]}${"*".repeat(Math.min(3, Math.max(1, local.length - 1)))}@${domain}`;
}
