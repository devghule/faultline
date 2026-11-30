import { Redis } from "ioredis";
import pg from "pg";

export interface Deps {
  databaseUrl: string;
  redisUrl: string;
  stop: () => Promise<void>;
}

/**
 * Real Postgres and Redis for integration tests.
 * CI: started with Testcontainers. Locally without Docker: set TEST_DATABASE_URL and
 * TEST_REDIS_URL to throwaway instances (the database is wiped before the run).
 */
export async function startDeps(): Promise<Deps> {
  const { TEST_DATABASE_URL, TEST_REDIS_URL } = process.env;
  if (TEST_DATABASE_URL && TEST_REDIS_URL) {
    const client = new pg.Client({ connectionString: TEST_DATABASE_URL });
    await client.connect();
    await client.query("DROP SCHEMA public CASCADE; CREATE SCHEMA public;");
    await client.end();
    const redis = new Redis(TEST_REDIS_URL);
    await redis.flushdb(); // cached items would otherwise outlive the wiped database
    redis.disconnect();
    return { databaseUrl: TEST_DATABASE_URL, redisUrl: TEST_REDIS_URL, stop: async () => {} };
  }

  const { PostgreSqlContainer } = await import("@testcontainers/postgresql");
  const { RedisContainer } = await import("@testcontainers/redis");
  const [postgres, redis] = await Promise.all([
    new PostgreSqlContainer("postgres:17-alpine").start(),
    new RedisContainer("redis:7.4-alpine").start(),
  ]);
  return {
    databaseUrl: postgres.getConnectionUri(),
    redisUrl: redis.getConnectionUrl(),
    stop: async () => {
      await Promise.all([postgres.stop(), redis.stop()]);
    },
  };
}
