import "reflect-metadata";

import { configureApp } from "@faultline/service-kit";
import type { INestApplication } from "@nestjs/common";
import type { App } from "supertest/types.js";
import { Test } from "@nestjs/testing";
import request from "supertest";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { startDeps, type Deps } from "./support.js";

let deps: Deps;
let app: INestApplication;
const server = (nest: INestApplication): App => nest.getHttpServer() as App;
const http = () => request(server(app));

async function createApp(env: Record<string, string>): Promise<INestApplication> {
  Object.assign(process.env, env);
  const { AppModule } = await import("../src/app.module.js");
  const moduleRef = await Test.createTestingModule({ imports: [AppModule] }).compile();
  const nest = configureApp(moduleRef.createNestApplication({ logger: false }));
  await nest.init();
  return nest;
}

beforeAll(async () => {
  deps = await startDeps();
  app = await createApp({
    DATABASE_URL: deps.databaseUrl,
    REDIS_URL: deps.redisUrl,
    RESTOCK_INTERVAL_SECONDS: "0",
    DB_POOL_MAX: "20",
    CHAOS_ENABLED: "true",
    CHAOS_TOKEN: "test-chaos-token-123",
  });
}, 120_000);

afterAll(async () => {
  await app.close();
  await deps.stop();
});

describe("inventory-service", () => {
  it("reports ready when Postgres and Redis answer", async () => {
    const res = await http().get("/readyz").expect(200);
    expect(res.body).toMatchObject({ status: "ready" });
  });

  it("lists seeded items and reads one by SKU (cached on second read)", async () => {
    const list = await http().get("/items").expect(200);
    expect(list.body).toHaveLength(20);
    const first = await http().get("/items/SKU-1001").expect(200);
    const second = await http().get("/items/SKU-1001").expect(200);
    expect(second.body).toEqual(first.body);
    await http().get("/items/NOPE").expect(404);
  });

  it("reserves stock idempotently and releases it", async () => {
    const before = (await http().get("/items/SKU-1002").expect(200)).body as { stock: number };
    const body = {
      orderId: "order-idem",
      items: [
        { sku: "SKU-1002", qty: 2 },
        { sku: "SKU-1002", qty: 1 },
      ],
    };

    const created = await http().post("/reservations").send(body).expect(201);
    expect(created.body).toMatchObject({ status: "reserved", totalCents: 3 * 2499 });
    await http().post("/reservations").send(body).expect(200); // replay: no second decrement

    const reserved = (await http().get("/items/SKU-1002").expect(200)).body as { stock: number };
    expect(reserved.stock).toBe(before.stock - 3);

    await http().delete("/reservations/order-idem").expect(204);
    await http().delete("/reservations/order-idem").expect(204); // idempotent
    const after = (await http().get("/items/SKU-1002").expect(200)).body as { stock: number };
    expect(after.stock).toBe(before.stock);
  });

  it("never oversells under concurrent reservations", async () => {
    // SKU-1020 starts with 50 units; 40 orders of 2 race for them, so exactly 25 can win.
    const results = await Promise.all(
      Array.from({ length: 40 }, (_, i) =>
        http()
          .post("/reservations")
          .send({ orderId: `race-${String(i)}`, items: [{ sku: "SKU-1020", qty: 2 }] }),
      ),
    );
    const statuses = results.map((r) => r.status);
    expect(statuses.filter((s) => s === 201)).toHaveLength(25);
    expect(statuses.filter((s) => s === 409)).toHaveLength(15);
    const item = (await http().get("/items/SKU-1020").expect(200)).body as { stock: number };
    expect(item.stock).toBe(0);
  });

  it("rejects unknown SKUs and invalid bodies without changing stock", async () => {
    await http()
      .post("/reservations")
      .send({ orderId: "bad-sku", items: [{ sku: "NOPE", qty: 1 }] })
      .expect(404);
    await http().get("/reservations/bad-sku").expect(404); // rolled back
    await http().post("/reservations").send({ orderId: "", items: [] }).expect(400);
  });
});

describe("database faults (real Postgres)", () => {
  const chaos = () => http().post("/chaos/faults").set("x-chaos-token", "test-chaos-token-123");
  const stop = (id: string) =>
    http().delete(`/chaos/faults/${id}`).set("x-chaos-token", "test-chaos-token-123").expect(204);
  const timed = async (fn: () => Promise<unknown>): Promise<number> => {
    const t = Date.now();
    await fn();
    return Date.now() - t;
  };

  it("slow_query: lock contention makes writes to the table wait", async () => {
    const fault = await chaos()
      .send({ type: "slow_query", params: { table: "items", hold_ms: 700 }, duration_s: 30 })
      .expect(201);
    await new Promise((r) => setTimeout(r, 150)); // let the side connection take the lock
    const slow = await timed(() =>
      http()
        .post("/reservations")
        .send({ orderId: "slow-1", items: [{ sku: "SKU-1003", qty: 1 }] })
        .expect(201),
    );
    expect(slow).toBeGreaterThanOrEqual(250);
    await stop(String(fault.body.id));
    // Stopping ends the fault, but a lock taken just before can still be held for one
    // hold_ms cycle; wait it out so the comparison measures the fault, not that tail.
    await new Promise((r) => setTimeout(r, 800));
    const fast = await timed(() =>
      http()
        .post("/reservations")
        .send({ orderId: "slow-2", items: [{ sku: "SKU-1003", qty: 1 }] })
        .expect(201),
    );
    expect(fast).toBeLessThan(250);
  });

  it("pool_exhaustion: requests fail once every connection is held", async () => {
    const fault = await chaos()
      .send({ type: "pool_exhaustion", params: { connections: 20 }, duration_s: 30 })
      .expect(201);
    await new Promise((r) => setTimeout(r, 300));
    await http().get("/reservations/slow-1").expect(500); // waits for the 2 s acquire timeout
    await stop(String(fault.body.id));
    await http().get("/reservations/slow-1").expect(200);
  }, 15_000);
});

describe("inventory-service with Redis down", () => {
  let degraded: INestApplication;

  beforeAll(async () => {
    degraded = await createApp({
      DATABASE_URL: deps.databaseUrl,
      REDIS_URL: "redis://127.0.0.1:1", // nothing listens here
      RESTOCK_INTERVAL_SECONDS: "0",
    });
  }, 60_000);

  afterAll(async () => {
    await degraded.close();
  });

  it("still serves reads from Postgres but reports not ready", async () => {
    await request(server(degraded)).get("/items/SKU-1001").expect(200);
    const ready = await request(server(degraded)).get("/readyz").expect(503);
    expect(ready.body).toMatchObject({ status: "not_ready" });
  });
});
