import { useCallback, useEffect, useState } from "react";

/** Seconds left on a cooldown, ticking once a second. `start(n)` (re)starts it; it never goes below zero. */
export function useCountdown(initialSeconds = 0): { seconds: number; start: (seconds: number) => void } {
  const [seconds, setSeconds] = useState(initialSeconds);
  useEffect(() => {
    if (seconds <= 0) return;
    const id = setTimeout(() => setSeconds((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(id);
  }, [seconds]);
  const start = useCallback((n: number) => setSeconds(Math.max(0, Math.floor(n))), []);
  return { seconds, start };
}
