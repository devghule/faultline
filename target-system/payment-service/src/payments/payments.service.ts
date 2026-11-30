import { randomUUID } from "node:crypto";

import { logger } from "@faultline/service-kit";
import { Inject, Injectable, NotFoundException } from "@nestjs/common";
import { metrics } from "@opentelemetry/api";
import type pg from "pg";

import { PG_POOL } from "../infra/infra.module.js";
import { GatewayClient, GatewayUnavailableError } from "./gateway.client.js";
import type { CreatePayment, Payment } from "./payment.types.js";

interface PaymentRow {
  id: string;
  order_id: string;
  amount_cents: number;
  currency: string;
  status: Payment["status"];
  gateway_ref: string | null;
  failure_reason: string | null;
  attempts: number;
}

const toPayment = (r: PaymentRow): Payment => ({
  id: r.id,
  orderId: r.order_id,
  amountCents: r.amount_cents,
  currency: r.currency,
  status: r.status,
  gatewayRef: r.gateway_ref,
  failureReason: r.failure_reason,
  attempts: r.attempts,
});

const COLUMNS =
  "id, order_id, amount_cents, currency, status, gateway_ref, failure_reason, attempts";

const payments = metrics.getMeter("payment-service").createCounter("payments.processed", {
  description: "Payment attempts by final status",
});

export type PaymentOutcome =
  | { kind: "settled"; payment: Payment; replay: boolean } // approved or declined
  | { kind: "in_progress"; payment: Payment }
  | { kind: "gateway_unavailable"; payment: Payment };

@Injectable()
export class PaymentsService {
  constructor(
    @Inject(PG_POOL) private readonly pool: pg.Pool,
    private readonly gateway: GatewayClient,
  ) {}

  /**
   * Idempotent charge. The first call claims the idempotency key with a `pending` row, then calls
   * the gateway outside any DB transaction (never hold a connection across a network call).
   * Replays return the settled result; a `failed` payment is retried on the next call.
   */
  async charge(req: CreatePayment): Promise<PaymentOutcome> {
    const key = req.idempotencyKey ?? req.orderId;
    const claimed = await this.pool.query<PaymentRow>(
      `INSERT INTO payments (id, idempotency_key, order_id, amount_cents, currency, status, attempts)
       VALUES ($1, $2, $3, $4, $5, 'pending', 1)
       ON CONFLICT (idempotency_key) DO NOTHING
       RETURNING ${COLUMNS}`,
      [randomUUID(), key, req.orderId, req.amountCents, req.currency],
    );

    let row = claimed.rows[0];
    if (!row) {
      const existing = await this.findByKey(key);
      if (existing.status === "approved" || existing.status === "declined") {
        return { kind: "settled", payment: toPayment(existing), replay: true };
      }
      if (existing.status === "pending")
        return { kind: "in_progress", payment: toPayment(existing) };
      // failed: try again under the same id (the gateway dedupes on it)
      const retried = await this.pool.query<PaymentRow>(
        `UPDATE payments SET status = 'pending', attempts = attempts + 1, updated_at = now()
          WHERE id = $1 AND status = 'failed' RETURNING ${COLUMNS}`,
        [existing.id],
      );
      row = retried.rows[0];
      if (!row) return { kind: "in_progress", payment: toPayment(await this.findByKey(key)) };
    }

    try {
      const charge = await this.gateway.charge(row.id, row.amount_cents, row.currency);
      const settled = await this.update(
        row.id,
        charge.status,
        charge.gatewayRef,
        charge.declineReason ?? null,
      );
      payments.add(1, { "payment.status": settled.status });
      return { kind: "settled", payment: settled, replay: false };
    } catch (err) {
      if (!(err instanceof GatewayUnavailableError)) throw err;
      const failed = await this.update(row.id, "failed", null, err.reason);
      payments.add(1, { "payment.status": "failed" });
      logger.error({ payment_id: row.id, reason: err.reason }, "payment gateway unavailable");
      return { kind: "gateway_unavailable", payment: failed };
    }
  }

  async get(id: string): Promise<Payment> {
    const { rows } = await this.pool.query<PaymentRow>(
      `SELECT ${COLUMNS} FROM payments WHERE id = $1`,
      [id],
    );
    const row = rows[0];
    if (!row) throw new NotFoundException({ statusCode: 404, message: `Unknown payment ${id}` });
    return toPayment(row);
  }

  private async findByKey(key: string): Promise<PaymentRow> {
    const { rows } = await this.pool.query<PaymentRow>(
      `SELECT ${COLUMNS} FROM payments WHERE idempotency_key = $1`,
      [key],
    );
    const row = rows[0];
    if (!row) throw new Error(`payment for key ${key} vanished`);
    return row;
  }

  private async update(
    id: string,
    status: Payment["status"],
    gatewayRef: string | null,
    reason: string | null,
  ): Promise<Payment> {
    const { rows } = await this.pool.query<PaymentRow>(
      `UPDATE payments SET status = $2, gateway_ref = $3, failure_reason = $4, updated_at = now()
        WHERE id = $1 RETURNING ${COLUMNS}`,
      [id, status, gatewayRef, reason],
    );
    const updated = rows[0];
    if (!updated) throw new Error(`payment ${id} vanished`);
    return toPayment(updated);
  }
}
