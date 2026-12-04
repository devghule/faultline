import { withTransaction } from "@faultline/service-kit";
import { ConflictException, Inject, Injectable, NotFoundException } from "@nestjs/common";
import { metrics } from "@opentelemetry/api";
import type pg from "pg";

import { PG_POOL } from "../infra/infra.module.js";
import { ItemCache } from "./item-cache.js";
import type { Item, Reservation, ReservationRequest } from "./inventory.types.js";

interface ItemRow {
  sku: string;
  name: string;
  price_cents: number;
  stock: number;
}

const toItem = (r: ItemRow): Item => ({
  sku: r.sku,
  name: r.name,
  priceCents: r.price_cents,
  stock: r.stock,
});

const meter = metrics.getMeter("inventory-service");
const cacheLookups = meter.createCounter("inventory.cache.lookups", {
  description: "Item cache lookups by result",
});
const reservationsCounter = meter.createCounter("inventory.reservations", {
  description: "Reservation attempts by outcome",
});

@Injectable()
export class InventoryService {
  constructor(
    @Inject(PG_POOL) private readonly pool: pg.Pool,
    private readonly cache: ItemCache,
  ) {}

  async listItems(): Promise<Item[]> {
    const cached = await this.cache.getAll();
    cacheLookups.add(1, { "cache.result": cached ? "hit" : "miss", "cache.key_type": "all" });
    if (cached) return cached;
    const { rows } = await this.pool.query<ItemRow>(
      "SELECT sku, name, price_cents, stock FROM items ORDER BY sku",
    );
    const items = rows.map(toItem);
    await this.cache.setAll(items);
    return items;
  }

  async getItem(sku: string): Promise<Item> {
    const cached = await this.cache.get(sku);
    cacheLookups.add(1, { "cache.result": cached ? "hit" : "miss", "cache.key_type": "item" });
    if (cached) return cached;
    const { rows } = await this.pool.query<ItemRow>(
      "SELECT sku, name, price_cents, stock FROM items WHERE sku = $1",
      [sku],
    );
    const row = rows[0];
    if (!row) throw new NotFoundException({ statusCode: 404, message: `Unknown SKU ${sku}` });
    const item = toItem(row);
    await this.cache.set(item);
    return item;
  }

  /**
   * Reserves stock for an order. Idempotent on orderId. Never oversells: each decrement is a
   * conditional UPDATE (`stock >= qty`) inside one transaction, so concurrent orders can't both win.
   */
  async reserve(req: ReservationRequest): Promise<{ reservation: Reservation; created: boolean }> {
    const merged = mergeLines(req.items);
    const result = await withTransaction(this.pool, async (client) => {
      const inserted = await client.query(
        "INSERT INTO reservations (order_id, status) VALUES ($1, 'reserved') ON CONFLICT (order_id) DO NOTHING",
        [req.orderId],
      );
      if (inserted.rowCount === 0) return { created: false };

      // Lock rows in a stable order to avoid deadlocks between concurrent reservations.
      for (const line of [...merged].sort((a, b) => a.sku.localeCompare(b.sku))) {
        const updated = await client.query(
          "UPDATE items SET stock = stock - $2, updated_at = now() WHERE sku = $1 AND stock >= $2",
          [line.sku, line.qty],
        );
        if (updated.rowCount === 0) {
          const exists = await client.query("SELECT 1 FROM items WHERE sku = $1", [line.sku]);
          if (exists.rowCount === 0)
            throw new NotFoundException({ statusCode: 404, message: `Unknown SKU ${line.sku}` });
          throw new ConflictException({
            statusCode: 409,
            message: `Insufficient stock for ${line.sku}`,
          });
        }
        await client.query(
          "INSERT INTO reservation_items (order_id, sku, qty) VALUES ($1, $2, $3)",
          [req.orderId, line.sku, line.qty],
        );
      }
      return { created: true };
    }).catch((err: unknown) => {
      const outcome =
        err instanceof ConflictException
          ? "insufficient_stock"
          : err instanceof NotFoundException
            ? "unknown_sku"
            : "error";
      reservationsCounter.add(1, { outcome });
      throw err;
    });

    reservationsCounter.add(1, { outcome: result.created ? "reserved" : "duplicate" });
    if (result.created) await this.cache.invalidate(merged.map((l) => l.sku));
    return { reservation: await this.getReservation(req.orderId), created: result.created };
  }

  /** Releases a reservation and returns its stock. Idempotent. */
  async release(orderId: string): Promise<void> {
    const skus = await withTransaction(this.pool, async (client) => {
      const res = await client.query(
        "UPDATE reservations SET status = 'released', updated_at = now() WHERE order_id = $1 AND status = 'reserved'",
        [orderId],
      );
      if (res.rowCount === 0) return [];
      const lines = await client.query<{ sku: string; qty: number }>(
        "SELECT sku, qty FROM reservation_items WHERE order_id = $1",
        [orderId],
      );
      for (const l of lines.rows) {
        await client.query(
          "UPDATE items SET stock = stock + $2, updated_at = now() WHERE sku = $1",
          [l.sku, l.qty],
        );
      }
      return lines.rows.map((l) => l.sku);
    });
    if (skus.length) {
      reservationsCounter.add(1, { outcome: "released" });
      await this.cache.invalidate(skus);
    }
  }

  async getReservation(orderId: string): Promise<Reservation> {
    const { rows } = await this.pool.query<{
      status: Reservation["status"];
      sku: string | null;
      qty: number | null;
      price_cents: number | null;
    }>(
      `SELECT r.status, ri.sku, ri.qty, i.price_cents
         FROM reservations r
         LEFT JOIN reservation_items ri ON ri.order_id = r.order_id
         LEFT JOIN items i ON i.sku = ri.sku
        WHERE r.order_id = $1
        ORDER BY ri.sku`,
      [orderId],
    );
    const first = rows[0];
    if (!first)
      throw new NotFoundException({ statusCode: 404, message: `Unknown reservation ${orderId}` });
    const items = rows
      .filter((r) => r.sku !== null)
      .map((r) => ({ sku: r.sku ?? "", qty: r.qty ?? 0, priceCents: r.price_cents ?? 0 }));
    return {
      orderId,
      status: first.status,
      items,
      totalCents: items.reduce((sum, i) => sum + i.qty * i.priceCents, 0),
    };
  }

  /** Replenishment job: tops up low stock so continuous load never drains the catalogue. */
  async restock(threshold: number, target: number): Promise<number> {
    const res = await this.pool.query<{ sku: string }>(
      "UPDATE items SET stock = $2, updated_at = now() WHERE stock < $1 AND sku <> 'SKU-1020' RETURNING sku",
      [threshold, target],
    );
    if (res.rows.length) await this.cache.invalidate(res.rows.map((r) => r.sku));
    return res.rows.length;
  }
}

/** Combines duplicate SKUs in one request: [{A,1},{A,2}] -> [{A,3}]. */
export function mergeLines(lines: { sku: string; qty: number }[]): { sku: string; qty: number }[] {
  const totals = new Map<string, number>();
  for (const l of lines) totals.set(l.sku, (totals.get(l.sku) ?? 0) + l.qty);
  return [...totals].map(([sku, qty]) => ({ sku, qty }));
}
