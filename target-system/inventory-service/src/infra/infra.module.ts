import { createPool } from "@faultline/service-kit";
import { Global, Inject, Module, type OnApplicationShutdown } from "@nestjs/common";
import { Redis } from "ioredis";
import type pg from "pg";

import { CONFIG, type Config, loadConfig } from "../config.js";

export const PG_POOL = Symbol("PG_POOL");
export const REDIS = Symbol("REDIS");

@Global()
@Module({
  providers: [
    { provide: CONFIG, useFactory: () => loadConfig() },
    {
      provide: PG_POOL,
      inject: [CONFIG],
      useFactory: (c: Config) =>
        createPool({
          connectionString: c.DATABASE_URL,
          max: c.DB_POOL_MAX,
          applicationName: c.SERVICE_NAME,
        }),
    },
    {
      provide: REDIS,
      inject: [CONFIG],
      // Fail fast instead of queueing commands while Redis is down, so the service can fall back to Postgres.
      useFactory: (c: Config) =>
        new Redis(c.REDIS_URL, {
          maxRetriesPerRequest: 1,
          enableOfflineQueue: false,
          connectTimeout: 1000,
          commandTimeout: 500,
        }),
    },
  ],
  exports: [CONFIG, PG_POOL, REDIS],
})
export class InfraModule implements OnApplicationShutdown {
  constructor(
    @Inject(PG_POOL) private readonly pool: pg.Pool,
    @Inject(REDIS) private readonly redis: Redis,
  ) {}

  async onApplicationShutdown(): Promise<void> {
    this.redis.disconnect();
    await this.pool.end();
  }
}
