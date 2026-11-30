import { HttpError, requestJson, UpstreamUnavailableError } from "@faultline/service-kit";
import { Inject, Injectable } from "@nestjs/common";

import { CONFIG, type Config } from "../config.js";

export interface Reservation {
  orderId: string;
  status: "reserved" | "released";
  totalCents: number;
}

export interface Payment {
  id: string;
  status: "pending" | "approved" | "declined" | "failed";
}

export type ReserveResult =
  | { ok: true; reservation: Reservation }
  | { ok: false; reason: "unknown_item" | "out_of_stock" | "unavailable"; detail: string };

export type ChargeResult =
  | { ok: true; payment: Payment }
  | {
      ok: false;
      reason: "declined" | "in_progress" | "unavailable";
      detail: string;
      payment?: Payment;
    };

const detail = (err: unknown): string =>
  err instanceof HttpError
    ? `http_${String(err.status)}`
    : err instanceof UpstreamUnavailableError
      ? "timeout_or_network"
      : String(err);

/** Calls to inventory-service and payment-service. Both are idempotent on the order id, so retries are safe. */
@Injectable()
export class Downstream {
  constructor(@Inject(CONFIG) private readonly config: Config) {}

  async reserve(orderId: string, items: { sku: string; qty: number }[]): Promise<ReserveResult> {
    try {
      const reservation = await requestJson<Reservation>(
        `${this.config.INVENTORY_URL}/reservations`,
        {
          method: "POST",
          body: { orderId, items },
          timeoutMs: this.config.INVENTORY_TIMEOUT_MS,
          retries: 2,
        },
      );
      return { ok: true, reservation };
    } catch (err) {
      if (err instanceof HttpError && err.status === 404)
        return { ok: false, reason: "unknown_item", detail: detail(err) };
      if (err instanceof HttpError && err.status === 409)
        return { ok: false, reason: "out_of_stock", detail: detail(err) };
      if (err instanceof HttpError && err.status < 500) throw err; // contract bug: surface as 500
      return { ok: false, reason: "unavailable", detail: detail(err) };
    }
  }

  async release(orderId: string): Promise<void> {
    await requestJson(`${this.config.INVENTORY_URL}/reservations/${encodeURIComponent(orderId)}`, {
      method: "DELETE",
      timeoutMs: this.config.INVENTORY_TIMEOUT_MS,
      retries: 2,
    });
  }

  async charge(orderId: string, amountCents: number): Promise<ChargeResult> {
    try {
      const payment = await requestJson<Payment>(`${this.config.PAYMENT_URL}/payments`, {
        method: "POST",
        body: { orderId, amountCents, currency: "INR" },
        timeoutMs: this.config.PAYMENT_TIMEOUT_MS,
        retries: 1,
      });
      return { ok: true, payment };
    } catch (err) {
      if (err instanceof HttpError && err.status === 402) {
        return {
          ok: false,
          reason: "declined",
          detail: "card_declined",
          payment: err.body as Payment,
        };
      }
      if (err instanceof HttpError && err.status === 409)
        return { ok: false, reason: "in_progress", detail: detail(err) };
      if (err instanceof HttpError && err.status < 500) throw err;
      return { ok: false, reason: "unavailable", detail: detail(err) };
    }
  }
}
