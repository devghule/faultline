import { randomUUID } from "node:crypto";

import { logger, withTransaction } from "@faultline/service-kit";
import { Inject, Injectable, NotFoundException } from "@nestjs/common";
import { context, metrics, propagation } from "@opentelemetry/api";
import type pg from "pg";

import { PG_POOL } from "../infra/infra.module.js";
import { Downstream } from "./downstream.js";
import type { Order, OrderPlacedEvent, OrderStatus, PlaceOrder } from "./order.types.js";

interface OrderRow {
  id: string;
  customer_id: string;
  status: OrderStatus;
  total_cents: number | null;
  payment_id: string | null;
  failure_reason: string | null;
  created_at: Date;
}

const ordersCounter = metrics.getMeter("order-service").createCounter("orders.placed", {
  description: "Order attempts by final status",
});

export interface PlaceResult {
  order: Order;
}

/**
 * Order saga: reserve stock -> charge payment -> confirm + emit order.placed (outbox).
 * Failures after the reservation are compensated by releasing it.
 */
@Injectable()
export class OrdersService {
  constructor(
    @Inject(PG_POOL) private readonly pool: pg.Pool,
    private readonly downstream: Downstream,
  ) {}

  async place(req: PlaceOrder): Promise<PlaceResult> {
    const id = randomUUID();
    await withTransaction(this.pool, async (c) => {
      await c.query("INSERT INTO orders (id, customer_id, status) VALUES ($1, $2, 'pending')", [
        id,
        req.customerId,
      ]);
      for (const line of mergeLines(req.items)) {
        await c.query("INSERT INTO order_items (order_id, sku, qty) VALUES ($1, $2, $3)", [
          id,
          line.sku,
          line.qty,
        ]);
      }
    });

    const reserved = await this.downstream.reserve(id, req.items);
    if (!reserved.ok) {
      const status: OrderStatus =
        reserved.reason === "unknown_item"
          ? "rejected_unknown_item"
          : reserved.reason === "out_of_stock"
            ? "rejected_out_of_stock"
            : "failed";
      return { order: await this.finish(id, status, { reason: `inventory_${reserved.detail}` }) };
    }
    const total = reserved.reservation.totalCents;

    const charged = await this.downstream.charge(id, total);
    if (!charged.ok) {
      if (charged.reason !== "in_progress") await this.compensate(id);
      const status: OrderStatus = charged.reason === "declined" ? "payment_declined" : "failed";
      return {
        order: await this.finish(id, status, {
          total,
          paymentId: charged.payment?.id ?? null,
          reason: `payment_${charged.detail}`,
        }),
      };
    }

    return { order: await this.confirm(id, req, total, charged.payment.id) };
  }

  async get(id: string): Promise<Order> {
    const { rows } = await this.pool.query<OrderRow>(
      "SELECT id, customer_id, status, total_cents, payment_id, failure_reason, created_at FROM orders WHERE id = $1",
      [id],
    );
    const row = rows[0];
    if (!row) throw new NotFoundException({ statusCode: 404, message: `Unknown order ${id}` });
    const items = await this.pool.query<{ sku: string; qty: number }>(
      "SELECT sku, qty FROM order_items WHERE order_id = $1 ORDER BY sku",
      [id],
    );
    return toOrder(row, items.rows);
  }

  /** Confirms the order and writes order.placed to the outbox in the same transaction. */
  private async confirm(
    id: string,
    req: PlaceOrder,
    total: number,
    paymentId: string,
  ): Promise<Order> {
    const event: OrderPlacedEvent = {
      eventId: randomUUID(),
      type: "order.placed",
      occurredAt: new Date().toISOString(),
      order: { id, customerId: req.customerId, totalCents: total, items: mergeLines(req.items) },
    };
    const traceContext: Record<string, string> = {};
    propagation.inject(context.active(), traceContext);

    await withTransaction(this.pool, async (c) => {
      await c.query(
        "UPDATE orders SET status = 'confirmed', total_cents = $2, payment_id = $3, updated_at = now() WHERE id = $1",
        [id, total, paymentId],
      );
      await c.query(
        "INSERT INTO outbox (routing_key, message_id, payload, trace_context) VALUES ('order.placed', $1, $2, $3)",
        [event.eventId, JSON.stringify(event), JSON.stringify(traceContext)],
      );
    });
    ordersCounter.add(1, { "order.status": "confirmed" });
    return this.get(id);
  }

  private async finish(
    id: string,
    status: OrderStatus,
    opts: { total?: number; paymentId?: string | null; reason: string },
  ): Promise<Order> {
    await this.pool.query(
      "UPDATE orders SET status = $2, total_cents = $3, payment_id = $4, failure_reason = $5, updated_at = now() WHERE id = $1",
      [id, status, opts.total ?? null, opts.paymentId ?? null, opts.reason],
    );
    ordersCounter.add(1, { "order.status": status });
    if (status === "failed") logger.error({ order_id: id, reason: opts.reason }, "order failed");
    return this.get(id);
  }

  /** Releases the stock of an order that can't be paid. A failure here leaks a reservation, so it's logged loudly. */
  private async compensate(id: string): Promise<void> {
    try {
      await this.downstream.release(id);
    } catch (err) {
      logger.error({ err, order_id: id }, "failed to release reservation; stock stays held");
    }
  }
}

function toOrder(row: OrderRow, items: { sku: string; qty: number }[]): Order {
  return {
    id: row.id,
    customerId: row.customer_id,
    status: row.status,
    totalCents: row.total_cents,
    paymentId: row.payment_id,
    failureReason: row.failure_reason,
    items,
    createdAt: row.created_at.toISOString(),
  };
}

export function mergeLines(lines: { sku: string; qty: number }[]): { sku: string; qty: number }[] {
  const totals = new Map<string, number>();
  for (const l of lines) totals.set(l.sku, (totals.get(l.sku) ?? 0) + l.qty);
  return [...totals].map(([sku, qty]) => ({ sku, qty }));
}
