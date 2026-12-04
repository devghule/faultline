import { logger } from "@faultline/service-kit";
import {
  Inject,
  Injectable,
  type OnApplicationBootstrap,
  type OnApplicationShutdown,
} from "@nestjs/common";
import { SpanStatusCode, trace } from "@opentelemetry/api";

import { CONFIG, type Config } from "../config.js";
import { InventoryService } from "./inventory.service.js";

const tracer = trace.getTracer("inventory-service");

/** Periodic background job, traced as its own root span (like a cron job in production). */
@Injectable()
export class RestockJob implements OnApplicationBootstrap, OnApplicationShutdown {
  private timer: NodeJS.Timeout | undefined;

  constructor(
    private readonly inventory: InventoryService,
    @Inject(CONFIG) private readonly config: Config,
  ) {}

  onApplicationBootstrap(): void {
    const seconds = this.config.RESTOCK_INTERVAL_SECONDS;
    if (seconds > 0) this.timer = setInterval(() => void this.run(), seconds * 1000);
  }

  onApplicationShutdown(): void {
    clearInterval(this.timer);
  }

  async run(): Promise<void> {
    await tracer.startActiveSpan("inventory.restock", async (span) => {
      try {
        const restocked = await this.inventory.restock(
          this.config.RESTOCK_THRESHOLD,
          this.config.RESTOCK_TARGET,
        );
        span.setAttribute("inventory.restocked_skus", restocked);
        if (restocked) logger.info({ restocked }, "restocked low items");
      } catch (err) {
        span.recordException(err as Error);
        span.setStatus({ code: SpanStatusCode.ERROR });
        logger.error({ err }, "restock job failed");
      } finally {
        span.end();
      }
    });
  }
}
