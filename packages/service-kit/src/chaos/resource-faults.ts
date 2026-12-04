import type { ActiveFault } from "./faults.js";

/**
 * memory_leak: retains filled buffers at `mb_per_s` until `max_mb`, the way an unbounded
 * in-process cache grows. The memory is real (RSS rises, GC works harder); nothing in
 * telemetry names the cause. Stopping the fault releases it.
 */
export class MemoryHog {
  private retained: Buffer[] = [];
  private timer: NodeJS.Timeout | undefined;

  constructor(private readonly fault: ActiveFault<"memory_leak">) {}

  start(): void {
    const { mb_per_s, max_mb } = this.fault.params;
    this.timer = setInterval(() => {
      if (this.retained.length >= max_mb) return;
      for (let i = 0; i < mb_per_s && this.retained.length < max_mb; i++) {
        // fill() touches every page so the memory is actually resident.
        this.retained.push(Buffer.alloc(1024 * 1024).fill(this.retained.length % 251));
      }
    }, 1_000);
    this.timer.unref();
  }

  get retainedMb(): number {
    return this.retained.length;
  }

  stop(): Promise<void> {
    clearInterval(this.timer);
    this.retained = [];
    return Promise.resolve();
  }
}
