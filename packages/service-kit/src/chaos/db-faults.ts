import { context } from "@opentelemetry/api";
import { suppressTracing } from "@opentelemetry/core";
import pg from "pg";

import type { ActiveFault } from "./faults.js";

/** Runs `fn` with tracing suppressed, so fault machinery never appears in traces. */
export function untraced<T>(fn: () => Promise<T>): Promise<T> {
  return context.with(suppressTracing(context.active()), fn);
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * slow_query: a side connection (outside the service's pool, untraced) repeatedly takes an
 * ACCESS EXCLUSIVE lock on `table` and holds it for `hold_ms`. The service's own queries on
 * that table block, exactly like lock contention from a rogue batch job or a migration. The
 * service's SQL text is unchanged, so nothing in its telemetry names the cause.
 */
export class LockContention {
  private stopped = false;
  private done: Promise<void> | undefined;

  constructor(
    private readonly connectionString: string,
    private readonly fault: ActiveFault<"slow_query">,
  ) {}

  start(): void {
    this.done = untraced(() => this.loop());
  }

  async stop(): Promise<void> {
    this.stopped = true;
    await this.done;
  }

  private async loop(): Promise<void> {
    const client = new pg.Client({
      connectionString: this.connectionString,
      application_name: "maintenance",
    });
    await client.connect();
    const table = pg.escapeIdentifier(this.fault.params.table);
    try {
      while (!this.stopped) {
        await client.query("BEGIN");
        await client.query(`LOCK TABLE ${table} IN ACCESS EXCLUSIVE MODE`);
        await sleep(this.fault.params.hold_ms);
        await client.query("COMMIT");
        await sleep(25); // let a few blocked queries through, like a real batch job
      }
    } finally {
      await client.query("ROLLBACK").catch(() => undefined);
      await client.end().catch(() => undefined);
    }
  }
}

/**
 * pool_exhaustion: checks out `connections` clients from the service's own pool and holds them
 * idle, like a leaked connection or a slow transaction. Requests queue for a connection and
 * fail after the pool's acquire timeout. Pool metrics show the real effect.
 */
export class PoolHog {
  private readonly held: pg.PoolClient[] = [];
  private stopped = false;

  constructor(
    private readonly pool: pg.Pool,
    private readonly fault: ActiveFault<"pool_exhaustion">,
  ) {}

  start(): void {
    void untraced(async () => {
      for (let i = 0; i < this.fault.params.connections && !this.stopped; i++) {
        try {
          this.held.push(await this.pool.connect());
        } catch {
          i--; // pool busy or acquire timed out: keep trying until we hold the target
          await sleep(50);
        }
      }
    });
  }

  stop(): Promise<void> {
    this.stopped = true;
    for (const client of this.held.splice(0)) client.release();
    return Promise.resolve();
  }
}
