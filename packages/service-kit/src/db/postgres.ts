import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";

import pg from "pg";

import type { HealthCheck } from "../health/health.module.js";
import { logger } from "../logger.js";

export interface PoolOptions {
  connectionString: string;
  /** Pool size. Small on purpose so pool exhaustion is a realistic failure. */
  max?: number;
  /** How long a request waits for a free connection before failing. */
  connectionTimeoutMs?: number;
  statementTimeoutMs?: number;
  applicationName: string;
}

export function createPool(opts: PoolOptions): pg.Pool {
  const pool = new pg.Pool({
    connectionString: opts.connectionString,
    max: opts.max ?? 10,
    connectionTimeoutMillis: opts.connectionTimeoutMs ?? 2000,
    idleTimeoutMillis: 30_000,
    statement_timeout: opts.statementTimeoutMs ?? 5000,
    application_name: opts.applicationName,
  });
  pool.on("error", (err) => {
    logger.error({ err }, "idle postgres client error");
  });
  return pool;
}

export function postgresHealthCheck(pool: pg.Pool): HealthCheck {
  return {
    name: "postgres",
    check: async () => {
      await pool.query("SELECT 1");
    },
  };
}

/** Runs `*.sql` files in `dir` in name order, once each, under an advisory lock. */
export async function runMigrations(pool: pg.Pool, dir: string): Promise<string[]> {
  const files = (await readdir(dir)).filter((f) => f.endsWith(".sql")).sort();
  const client = await pool.connect();
  const applied: string[] = [];
  try {
    await client.query("SELECT pg_advisory_lock(727274)");
    await client.query(
      "CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())",
    );
    const done = new Set(
      (await client.query<{ version: string }>("SELECT version FROM schema_migrations")).rows.map(
        (r) => r.version,
      ),
    );
    for (const file of files) {
      if (done.has(file)) continue;
      const sql = await readFile(join(dir, file), "utf8");
      await client.query("BEGIN");
      try {
        await client.query(sql);
        await client.query("INSERT INTO schema_migrations (version) VALUES ($1)", [file]);
        await client.query("COMMIT");
        applied.push(file);
      } catch (err) {
        await client.query("ROLLBACK");
        throw err;
      }
    }
  } finally {
    await client.query("SELECT pg_advisory_unlock(727274)").catch(() => undefined);
    client.release();
  }
  if (applied.length) logger.info({ applied }, "migrations applied");
  return applied;
}

/** Runs `fn` in a transaction on one pooled client. */
export async function withTransaction<T>(
  pool: pg.Pool,
  fn: (client: pg.PoolClient) => Promise<T>,
): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const result = await fn(client);
    await client.query("COMMIT");
    return result;
  } catch (err) {
    await client.query("ROLLBACK").catch(() => undefined);
    throw err;
  } finally {
    client.release();
  }
}
