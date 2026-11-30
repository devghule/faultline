/**
 * Paths that must never produce telemetry.
 *
 * - /healthz, /readyz: probe noise.
 * - /chaos: fault switches. ADR 0006 ground-truth isolation: Faultline may only see a
 *   fault's effects, never the switch that caused it.
 */
const IGNORED_PREFIXES = ["/healthz", "/readyz", "/chaos"] as const;

export function isIgnoredPath(url: string | undefined): boolean {
  if (!url) return false;
  const path = url.split("?", 1)[0] ?? "";
  return IGNORED_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`));
}
