import { getJson } from "@/lib/http";
import type { Health } from "@/types/health";

export function fetchHealth(): Promise<Health> {
  return getJson<Health>("/healthz");
}
