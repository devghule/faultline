import { logger } from "@faultline/service-kit";
import {
  Inject,
  Injectable,
  type OnApplicationBootstrap,
  type OnApplicationShutdown,
} from "@nestjs/common";
import {
  context,
  metrics,
  propagation,
  ROOT_CONTEXT,
  SpanKind,
  SpanStatusCode,
  trace,
} from "@opentelemetry/api";
import type pg from "pg";

import { CONFIG, type Config } from "../config.js";
import { PG_POOL } from "../infra/infra.module.js";
import { EventPublisher } from "./publisher.js";

interface OutboxRow {
  id: string;
  routing_key: string;
  message_id: string;
  payload: unknown;
  trace_context: Record<string, string>;
  created_at: Date;
}

const tracer = trace.getTracer("order-service");
const meter = metrics.getMeter("order-service");
const published = meter.createCounter("outbox.published", {
  description: "Outbox events published to RabbitMQ",
});
const publishFailures = meter.createCounter("outbox.publish_failures", {
  description: "Failed publish attempts",
});
const publishLag = meter.createHistogram("outbox.publish_lag", {
  description: "Time from writing an event to publishing it",
  unit: "s",
  advice: { explicitBucketBoundaries: [0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300] },
});

/**
 * Polls the outbox and publishes pending events. FOR UPDATE SKIP LOCKED lets several
 * replicas run the relay without publishing the same event twice concurrently.
 * Each publish continues the trace of the request that created the event.
 */
@Injectable()
export class OutboxRelay implements OnApplicationBootstrap, OnApplicationShutdown {
  private timer: NodeJS.Timeout | undefined;
  private running = false;
  private stopped = false;

  constructor(
    @Inject(PG_POOL) private readonly pool: pg.Pool,
    private readonly publisher: EventPublisher,
    @Inject(CONFIG) private readonly config: Config,
  ) {}

  onApplicationBootstrap(): void {
    meter
      .createObservableGauge("outbox.backlog", {
        description: "Events written but not yet published",
      })
      .addCallback(async (result) => {
        const { rows } = await this.pool.query<{ n: number }>(
          "SELECT count(*)::int AS n FROM outbox WHERE published_at IS NULL",
        );
        result.observe(rows[0]?.n ?? 0);
      });
    this.schedule();
  }

  onApplicationShutdown(): void {
    this.stopped = true;
    clearTimeout(this.timer);
  }

  /** Publishes one batch; returns how many events were published. Exposed for tests. */
  async drain(): Promise<number> {
    if (this.running) return 0;
    this.running = true;
    let count = 0;
    let client: pg.PoolClient | undefined;
    try {
      client = await this.pool.connect();
      await client.query("BEGIN");
      const { rows } = await client.query<OutboxRow>(
        `SELECT id, routing_key, message_id, payload, trace_context, created_at FROM outbox
          WHERE published_at IS NULL ORDER BY id LIMIT $1 FOR UPDATE SKIP LOCKED`,
        [this.config.OUTBOX_BATCH],
      );
      for (const row of rows) {
        const ok = await this.publishOne(row);
        if (!ok) {
          await client.query("UPDATE outbox SET attempts = attempts + 1 WHERE id = $1", [row.id]);
          break; // broker unhappy: stop the batch to keep order, retry next tick
        }
        await client.query(
          "UPDATE outbox SET published_at = now(), attempts = attempts + 1 WHERE id = $1",
          [row.id],
        );
        count++;
      }
      await client.query("COMMIT");
    } catch (err) {
      await client?.query("ROLLBACK").catch(() => undefined);
      logger.error({ err }, "outbox relay failed");
    } finally {
      client?.release();
      this.running = false;
    }
    return count;
  }

  private async publishOne(row: OutboxRow): Promise<boolean> {
    const parent = propagation.extract(ROOT_CONTEXT, row.trace_context);
    return context.with(parent, () =>
      tracer.startActiveSpan(
        `${row.routing_key} publish`,
        { kind: SpanKind.PRODUCER },
        async (span) => {
          span.setAttributes({
            "messaging.system": "rabbitmq",
            "messaging.destination.name": "orders",
            "messaging.rabbitmq.destination.routing_key": row.routing_key,
            "messaging.message.id": row.message_id,
          });
          try {
            await this.publisher.publish({
              routingKey: row.routing_key,
              messageId: row.message_id,
              body: row.payload,
              timestamp: row.created_at,
            });
            published.add(1, { "messaging.rabbitmq.destination.routing_key": row.routing_key });
            publishLag.record((Date.now() - row.created_at.getTime()) / 1000);
            return true;
          } catch (err) {
            publishFailures.add(1);
            span.recordException(err as Error);
            span.setStatus({ code: SpanStatusCode.ERROR });
            logger.warn({ err, message_id: row.message_id }, "outbox publish failed, will retry");
            return false;
          } finally {
            span.end();
          }
        },
      ),
    );
  }

  private schedule(): void {
    if (this.stopped) return;
    this.timer = setTimeout(() => {
      void this.drain().finally(() => {
        this.schedule();
      });
    }, this.config.OUTBOX_POLL_MS);
  }
}
