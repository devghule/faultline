import { randomUUID } from "node:crypto";

import { z } from "zod";

/** Core 5 fault types (ADR 0006) plus the in-process M4 faults (ADR 0009). */
export const FAULT_TYPES = [
  "latency",
  "error_rate",
  "slow_query",
  "pool_exhaustion",
  "upstream_timeout",
  "memory_leak",
] as const;
export type FaultType = (typeof FAULT_TYPES)[number];

const pathPrefix = z.string().startsWith("/").max(200).optional();

export const faultParamsSchema = {
  latency: z.object({
    ms: z.number().int().min(1).max(30_000),
    jitter_ms: z.number().int().min(0).max(10_000).default(0),
    path_prefix: pathPrefix,
  }),
  error_rate: z.object({
    ratio: z.number().min(0).max(1),
    status: z.union([z.literal(500), z.literal(502), z.literal(503)]).default(500),
    path_prefix: pathPrefix,
  }),
  slow_query: z.object({
    /** How long each lock is held; real queries on the table wait up to this long. */
    hold_ms: z.number().int().min(50).max(4_000).default(1_500),
    table: z.string().min(1).max(63),
  }),
  pool_exhaustion: z.object({ connections: z.number().int().min(1).max(100) }),
  upstream_timeout: z.object({
    ms: z.number().int().min(1_000).max(120_000).default(30_000),
    path_prefix: pathPrefix,
  }),
  memory_leak: z.object({
    /** Memory retained per second, like a cache that never evicts. */
    mb_per_s: z.number().int().min(1).max(50).default(4),
    /** Stop growing here so the container is not OOM-killed during a run. */
    max_mb: z.number().int().min(16).max(1_024).default(400),
  }),
} satisfies Record<FaultType, z.ZodType>;

export type FaultParams = { [K in FaultType]: z.infer<(typeof faultParamsSchema)[K]> };

export const activateFaultSchema = z.object({
  type: z.enum(FAULT_TYPES),
  params: z.record(z.string(), z.unknown()).default({}),
  duration_s: z.number().int().min(1).max(3_600).default(300),
});

export interface ActiveFault<T extends FaultType = FaultType> {
  id: string;
  type: T;
  params: FaultParams[T];
  startedAt: string;
  expiresAt: string;
}

/** In-memory registry of active faults with automatic expiry. */
export class FaultRegistry {
  private readonly faults = new Map<string, ActiveFault>();
  private readonly timers = new Map<string, NodeJS.Timeout>();
  private readonly listeners: ((event: "start" | "stop", fault: ActiveFault) => void)[] = [];

  constructor(private readonly now: () => number = Date.now) {}

  onChange(listener: (event: "start" | "stop", fault: ActiveFault) => void): void {
    this.listeners.push(listener);
  }

  add<T extends FaultType>(type: T, params: FaultParams[T], durationS: number): ActiveFault<T> {
    const start = this.now();
    const fault: ActiveFault<T> = {
      id: randomUUID(),
      type,
      params,
      startedAt: new Date(start).toISOString(),
      expiresAt: new Date(start + durationS * 1000).toISOString(),
    };
    this.faults.set(fault.id, fault);
    const timer = setTimeout(() => this.remove(fault.id), durationS * 1000);
    timer.unref();
    this.timers.set(fault.id, timer);
    for (const l of this.listeners) l("start", fault);
    return fault;
  }

  remove(id: string): boolean {
    const fault = this.faults.get(id);
    if (!fault) return false;
    clearTimeout(this.timers.get(id));
    this.timers.delete(id);
    this.faults.delete(id);
    for (const l of this.listeners) l("stop", fault);
    return true;
  }

  list(): ActiveFault[] {
    return [...this.faults.values()];
  }

  active<T extends FaultType>(type: T): ActiveFault<T>[] {
    return this.list().filter((f): f is ActiveFault<T> => f.type === type);
  }

  clear(): void {
    for (const id of [...this.faults.keys()]) this.remove(id);
  }
}

export function matchesPath(prefix: string | undefined, path: string): boolean {
  return (
    prefix === undefined ||
    path === prefix ||
    path.startsWith(prefix.endsWith("/") ? prefix : `${prefix}/`) ||
    path.startsWith(`${prefix}?`)
  );
}
