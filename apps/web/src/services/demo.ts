import { getJson, postJson } from "@/lib/http";
import type { Costs, DemoStatus } from "@/types/demo";

export const fetchDemoStatus = () => getJson<DemoStatus>("/api/demo");
export const breakSomething = (fault: string) =>
  postJson<{ id: string; fault: string; ends_at: string }>("/api/demo/faults", { fault });
export const fetchCosts = () => getJson<Costs>("/api/costs");
