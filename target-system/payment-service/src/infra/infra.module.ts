import { createPool } from "@faultline/service-kit";
import { Global, Inject, Module, type OnApplicationShutdown } from "@nestjs/common";
import type pg from "pg";

import { CONFIG, type Config, loadConfig } from "../config.js";

export const PG_POOL = Symbol("PG_POOL");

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
  ],
  exports: [CONFIG, PG_POOL],
})
export class InfraModule implements OnApplicationShutdown {
  constructor(@Inject(PG_POOL) private readonly pool: pg.Pool) {}

  async onApplicationShutdown(): Promise<void> {
    await this.pool.end();
  }
}
