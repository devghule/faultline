import { fileURLToPath } from "node:url";

import {
  ChaosModule,
  HealthModule,
  postgresHealthCheck,
  runMigrations,
} from "@faultline/service-kit";
import { Inject, Module, type OnModuleInit } from "@nestjs/common";
import { Redis } from "ioredis";
import type pg from "pg";

import { CONFIG, type Config } from "./config.js";
import { InfraModule, PG_POOL, REDIS } from "./infra/infra.module.js";
import { InventoryController } from "./inventory/inventory.controller.js";
import { InventoryService } from "./inventory/inventory.service.js";
import { ItemCache } from "./inventory/item-cache.js";
import { RestockJob } from "./inventory/restock.job.js";

export const MIGRATIONS_DIR = fileURLToPath(new URL("../migrations", import.meta.url));

@Module({
  imports: [
    ChaosModule.register({
      inject: [PG_POOL, CONFIG],
      useFactory: (pool: pg.Pool, config: Config) => ({
        supported: ["latency", "error_rate", "slow_query", "pool_exhaustion", "memory_leak"],
        db: { pool, connectionString: config.DATABASE_URL, lockableTables: ["items"] },
      }),
    }),
    InfraModule,
    HealthModule.register({
      inject: [PG_POOL, REDIS],
      useFactory: (pool: pg.Pool, redis: Redis) => [
        postgresHealthCheck(pool),
        {
          name: "redis",
          check: async () => {
            await redis.ping();
          },
        },
      ],
    }),
  ],
  controllers: [InventoryController],
  providers: [InventoryService, ItemCache, RestockJob],
})
export class AppModule implements OnModuleInit {
  constructor(@Inject(PG_POOL) private readonly pool: pg.Pool) {}

  async onModuleInit(): Promise<void> {
    await runMigrations(this.pool, MIGRATIONS_DIR);
  }
}
