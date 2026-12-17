"use client";

import { useEffect, useRef, type ClipboardEvent, type KeyboardEvent } from "react";
import { cx } from "@/components/ui/primitives";
import { cleanOtp, OTP_LENGTH } from "@/lib/validation";

/**
 * Six boxes for a one-time code. Digits only, paste-friendly (a pasted code fills every box), the caret moves
 * on its own, Backspace steps back, and browsers/phones can offer the code from the email or SMS
 * (autocomplete="one-time-code"). Announced to screen readers as one labelled group.
 */
export function OtpInput({
  value,
  onChange,
  onComplete,
  disabled = false,
  invalid = false,
  autoFocus = true,
  label = "Six-digit verification code",
}: {
  value: string;
  onChange: (value: string) => void;
  onComplete?: (value: string) => void;
  disabled?: boolean;
  invalid?: boolean;
  autoFocus?: boolean;
  label?: string;
}) {
  const refs = useRef<Array<HTMLInputElement | null>>([]);
  const digits = Array.from({ length: OTP_LENGTH }, (_, i) => value[i] ?? "");

  useEffect(() => {
    if (autoFocus) refs.current[0]?.focus();
  }, [autoFocus]);

  const set = (next: string, focusAt?: number) => {
    const clean = cleanOtp(next);
    onChange(clean);
    if (focusAt !== undefined) refs.current[Math.min(focusAt, OTP_LENGTH - 1)]?.focus();
    if (clean.length === OTP_LENGTH) onComplete?.(clean);
  };

  const onKeyDown = (index: number, event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Backspace" && !digits[index] && index > 0) {
      event.preventDefault();
      set(value.slice(0, index - 1), index - 1);
    } else if (event.key === "ArrowLeft" && index > 0) {
      event.preventDefault();
      refs.current[index - 1]?.focus();
    } else if (event.key === "ArrowRight" && index < OTP_LENGTH - 1) {
      event.preventDefault();
      refs.current[index + 1]?.focus();
    }
  };

  const onPaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const pasted = cleanOtp(event.clipboardData.getData("text"));
    if (!pasted) return;
    event.preventDefault();
    set(pasted, pasted.length);
  };

  return (
    <div role="group" aria-label={label} className="flex justify-between gap-2" data-testid="otp">
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(el) => {
            refs.current[index] = el;
          }}
          value={digit}
          inputMode="numeric"
          autoComplete={index === 0 ? "one-time-code" : "off"}
          maxLength={1}
          pattern="[0-9]*"
          aria-label={`Digit ${index + 1} of ${OTP_LENGTH}`}
          aria-invalid={invalid || undefined}
          disabled={disabled}
          onChange={(e) => {
            const typed = cleanOtp(e.target.value);
            if (!typed) return set(value.slice(0, index) + value.slice(index + 1));
            set(value.slice(0, index) + typed + value.slice(index + 1), index + typed.length);
          }}
          onKeyDown={(e) => onKeyDown(index, e)}
          onPaste={onPaste}
          onFocus={(e) => e.currentTarget.select()}
          className={cx(
            "h-12 w-11 rounded-lg border bg-white text-center text-xl font-semibold tabular-nums text-slate-900 shadow-card outline-none transition sm:w-12",
            "focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:opacity-60",
            invalid ? "border-rose-400 bg-rose-50" : "border-slate-300",
          )}
        />
      ))}
    </div>
  );
}
