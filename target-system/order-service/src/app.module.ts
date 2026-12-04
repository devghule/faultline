import { fileURLToPath } from "node:url";

import {
  ChaosModule,
  HealthModule,
  postgresHealthCheck,
  runMigrations,
} from "@faultline/service-kit";
import { Inject, Module, type OnModuleInit } from "@nestjs/common";
import type pg from "pg";

import { OutboxRelay } from "./events/outbox.relay.js";
import { EventPublisher } from "./events/publisher.js";
import { InfraModule, PG_POOL } from "./infra/infra.module.js";
import { Downstream } from "./orders/downstream.js";
import { OrdersController } from "./orders/orders.controller.js";
import { OrdersService } from "./orders/orders.service.js";

export const MIGRATIONS_DIR = fileURLToPath(new URL("../migrations", import.meta.url));

@Module({
  imports: [
    ChaosModule.register({
      useFactory: () => ({ supported: ["latency", "error_rate", "memory_leak"] }),
    }),
    InfraModule,
    // Readiness depends on Postgres only. If RabbitMQ is down, orders still succeed and events
    // wait in the outbox (visible as outbox.backlog), which is exactly the degraded mode we want.
    HealthModule.register({
      inject: [PG_POOL],
      useFactory: (pool: pg.Pool) => [postgresHealthCheck(pool)],
    }),
  ],
  controllers: [OrdersController],
  providers: [OrdersService, Downstream, EventPublisher, OutboxRelay],
})
export class AppModule implements OnModuleInit {
  constructor(@Inject(PG_POOL) private readonly pool: pg.Pool) {}

  async onModuleInit(): Promise<void> {
    await runMigrations(this.pool, MIGRATIONS_DIR);
  }
}
