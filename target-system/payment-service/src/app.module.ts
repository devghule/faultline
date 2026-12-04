import { fileURLToPath } from "node:url";

import {
  ChaosModule,
  HealthModule,
  postgresHealthCheck,
  runMigrations,
} from "@faultline/service-kit";
import { Inject, Module, type OnModuleInit } from "@nestjs/common";
import type pg from "pg";

import { CONFIG, type Config } from "./config.js";
import { InfraModule, PG_POOL } from "./infra/infra.module.js";
import { GatewayClient } from "./payments/gateway.client.js";
import { PaymentsController } from "./payments/payments.controller.js";
import { PaymentsService } from "./payments/payments.service.js";

export const MIGRATIONS_DIR = fileURLToPath(new URL("../migrations", import.meta.url));

@Module({
  imports: [
    ChaosModule.register({
      inject: [PG_POOL, CONFIG],
      useFactory: (pool: pg.Pool, config: Config) => ({
        supported: ["latency", "error_rate", "slow_query", "pool_exhaustion", "memory_leak"],
        db: { pool, connectionString: config.DATABASE_URL, lockableTables: ["payments"] },
      }),
    }),
    InfraModule,
    // The gateway is deliberately not a readiness check: a vendor outage must not take us out
    // of the load balancer, it must surface as failed payments.
    HealthModule.register({
      inject: [PG_POOL],
      useFactory: (pool: pg.Pool) => [postgresHealthCheck(pool)],
    }),
  ],
  controllers: [PaymentsController],
  providers: [PaymentsService, GatewayClient],
})
export class AppModule implements OnModuleInit {
  constructor(@Inject(PG_POOL) private readonly pool: pg.Pool) {}

  async onModuleInit(): Promise<void> {
    await runMigrations(this.pool, MIGRATIONS_DIR);
  }
}
