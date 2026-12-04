import { useEffect, useState } from "react";

/** Seconds left until `iso` (0 when past or unset), ticking every second. */
export function useCountdown(iso: string | null | undefined): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!iso) return;
    const t = window.setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => {
      window.clearInterval(t);
    };
  }, [iso]);
  return iso ? Math.max(0, Math.ceil((new Date(iso).getTime() - now) / 1000)) : 0;
}

export const mmss = (s: number) =>
  `${String(Math.floor(s / 60))}:${String(s % 60).padStart(2, "0")}`;
