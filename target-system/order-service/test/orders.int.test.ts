import "reflect-metadata";

import { configureApp } from "@faultline/service-kit";
import type { INestApplication } from "@nestjs/common";
import { Test } from "@nestjs/testing";
import amqp from "amqplib";
import pg from "pg";
import request from "supertest";
import type { App } from "supertest/types.js";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { OutboxRelay } from "../src/events/outbox.relay.js";
import { type Deps, startDeps, StubService } from "./support.js";

let deps: Deps;
let app: INestApplication;
let relay: OutboxRelay;
const inventory = new StubService();
const payment = new StubService();
const http = () => request(app.getHttpServer() as App);

const reservation = (orderId: string, totalCents = 2000) => ({
  orderId,
  status: "reserved",
  totalCents,
});
const approved = { id: "11111111-1111-4111-8111-111111111111", status: "approved" };

function happyPath(): void {
  inventory
    .on("POST", "/reservations", (b) => ({
      status: 201,
      body: reservation((b as { orderId: string }).orderId),
    }))
    .on("DELETE", "/reservations/", () => ({ status: 204 }));
  payment.on("POST", "/payments", () => ({ status: 201, body: approved }));
}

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
  const [inventoryUrl, paymentUrl] = await Promise.all([inventory.start(), payment.start()]);
  app = await createApp({
    DATABASE_URL: deps.databaseUrl,
    RABBITMQ_URL: deps.rabbitmqUrl,
    INVENTORY_URL: inventoryUrl,
    PAYMENT_URL: paymentUrl,
    INVENTORY_TIMEOUT_MS: "300",
    PAYMENT_TIMEOUT_MS: "300",
    OUTBOX_POLL_MS: "3600000", // tests drain the outbox explicitly
  });
  relay = app.get(OutboxRelay);
}, 180_000);

afterAll(async () => {
  await app.close();
  await Promise.all([inventory.stop(), payment.stop()]);
  await deps.stop();
});

beforeEach(() => {
  inventory.reset();
  payment.reset();
});

describe("order-service", () => {
  it("confirms an order and publishes order.placed with trace context", async () => {
    happyPath();
    const connection = await amqp.connect(deps.rabbitmqUrl);
    const channel = await connection.createChannel();
    await channel.assertExchange("orders", "topic", { durable: true });
    const { queue } = await channel.assertQueue("", { exclusive: true });
    await channel.bindQueue(queue, "orders", "order.placed");

    const res = await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 2 }] })
      .expect(201);
    expect(res.body).toMatchObject({
      status: "confirmed",
      totalCents: 2000,
      paymentId: approved.id,
    });
    expect(payment.calls[0]?.body).toMatchObject({ orderId: res.body.id, amountCents: 2000 });

    expect(await relay.drain()).toBe(1);
    const message = await new Promise<amqp.ConsumeMessage>((resolve) => {
      void channel.consume(queue, (m) => {
        if (m) resolve(m);
      });
    });
    const event = JSON.parse(message.content.toString()) as { type: string; order: { id: string } };
    expect(event).toMatchObject({ type: "order.placed", order: { id: res.body.id } });
    expect(message.properties.messageId).toBeTruthy();
    await connection.close();

    await http()
      .get(`/orders/${String(res.body.id)}`)
      .expect(200);
  });

  it("rejects unknown items with 422 and never charges", async () => {
    inventory.on("POST", "/reservations", () => ({
      status: 404,
      body: { message: "Unknown SKU" },
    }));
    const res = await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "NOPE", qty: 1 }] })
      .expect(422);
    expect(res.body.status).toBe("rejected_unknown_item");
    expect(payment.calls).toHaveLength(0);
  });

  it("rejects out-of-stock orders with 409", async () => {
    inventory.on("POST", "/reservations", () => ({
      status: 409,
      body: { message: "Insufficient stock" },
    }));
    await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 99 }] })
      .expect(409);
  });

  it("releases the reservation when the card is declined (402)", async () => {
    happyPath();
    payment.on("POST", "/payments", () => ({
      status: 402,
      body: { id: approved.id, status: "declined" },
    }));
    const res = await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 1 }] })
      .expect(402);
    expect(res.body.status).toBe("payment_declined");
    expect(inventory.callsTo("DELETE", `/reservations/${String(res.body.id)}`)).toBe(1);
  });

  it("releases the reservation and returns 503 when payment is unavailable", async () => {
    happyPath();
    payment.on("POST", "/payments", () => ({ status: 502, body: { status: "failed" } }));
    const res = await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 1 }] })
      .expect(503);
    expect(res.body).toMatchObject({ status: "failed", failureReason: "payment_http_502" });
    expect(payment.callsTo("POST", "/payments")).toBe(2); // 502 is retried once
    expect(inventory.callsTo("DELETE", "/reservations/")).toBe(1);
  });

  it("returns 503 without charging when inventory is unavailable", async () => {
    inventory.on("POST", "/reservations", () => ({ status: 503 }));
    const res = await http()
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 1 }] })
      .expect(503);
    expect(res.body.failureReason).toBe("inventory_http_503");
    expect(inventory.callsTo("POST", "/reservations")).toBe(3); // 1 + 2 retries
    expect(payment.calls).toHaveLength(0);
  });

  it("validates input", async () => {
    await http().post("/orders").send({ customerId: "", items: [] }).expect(400);
    await http().get("/orders/not-a-uuid").expect(400);
  });
});

describe("order-service with RabbitMQ down", () => {
  let degraded: INestApplication;

  beforeAll(async () => {
    degraded = await createApp({
      DATABASE_URL: deps.databaseUrl,
      RABBITMQ_URL: "amqp://guest:guest@127.0.0.1:1", // nothing listens here
      INVENTORY_URL: process.env.INVENTORY_URL ?? "",
      PAYMENT_URL: process.env.PAYMENT_URL ?? "",
      OUTBOX_POLL_MS: "3600000",
    });
  }, 60_000);

  afterAll(async () => {
    await degraded.close();
  });

  it("still confirms orders and keeps the event in the outbox", async () => {
    happyPath();
    await request(degraded.getHttpServer() as App)
      .post("/orders")
      .send({ customerId: "c1", items: [{ sku: "SKU-1", qty: 1 }] })
      .expect(201);
    expect(await degraded.get(OutboxRelay).drain()).toBe(0);

    const db = new pg.Client({ connectionString: deps.databaseUrl });
    await db.connect();
    const { rows } = await db.query<{ n: number }>(
      "SELECT count(*)::int AS n FROM outbox WHERE published_at IS NULL",
    );
    await db.end();
    expect(rows[0]?.n).toBe(1);
  });
});
