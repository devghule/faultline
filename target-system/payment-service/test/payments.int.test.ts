import "reflect-metadata";

import { configureApp } from "@faultline/service-kit";
import type { INestApplication } from "@nestjs/common";
import { Test } from "@nestjs/testing";
import request from "supertest";
import type { App } from "supertest/types.js";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { type Db, startPostgres, StubGateway } from "./support.js";

let db: Db;
let app: INestApplication;
const gateway = new StubGateway();
const http = () => request(app.getHttpServer() as App);
let n = 0;
const order = () => `ord-${String(Date.now())}-${String(n++)}`;

beforeAll(async () => {
  db = await startPostgres();
  const gatewayUrl = await gateway.start();
  Object.assign(process.env, {
    DATABASE_URL: db.databaseUrl,
    GATEWAY_URL: gatewayUrl,
    GATEWAY_TIMEOUT_MS: "300",
    GATEWAY_RETRIES: "1",
  });
  const { AppModule } = await import("../src/app.module.js");
  const moduleRef = await Test.createTestingModule({ imports: [AppModule] }).compile();
  app = configureApp(moduleRef.createNestApplication({ logger: false }));
  await app.init();
}, 120_000);

afterAll(async () => {
  await app.close();
  await gateway.stop();
  await db.stop();
});

beforeEach(() => {
  gateway.mode = "approve";
  gateway.delayMs = 0;
  gateway.calls.length = 0;
});

describe("payment-service", () => {
  it("approves a payment and replays it without charging twice", async () => {
    const orderId = order();
    const first = await http().post("/payments").send({ orderId, amountCents: 1999 }).expect(201);
    expect(first.body).toMatchObject({ orderId, status: "approved", attempts: 1 });

    const replay = await http().post("/payments").send({ orderId, amountCents: 1999 }).expect(200);
    expect(replay.body).toEqual(first.body);
    expect(gateway.calls).toHaveLength(1);

    const fetched = await http()
      .get(`/payments/${String(first.body.id)}`)
      .expect(200);
    expect(fetched.body.status).toBe("approved");
  });

  it("returns 402 for a declined card", async () => {
    gateway.mode = "decline";
    const res = await http()
      .post("/payments")
      .send({ orderId: order(), amountCents: 500 })
      .expect(402);
    expect(res.body).toMatchObject({ status: "declined", failureReason: "card_declined" });
  });

  it("returns 502 when the gateway fails, then succeeds on retry with the same reference", async () => {
    const orderId = order();
    gateway.mode = "error";
    const failed = await http().post("/payments").send({ orderId, amountCents: 700 }).expect(502);
    expect(failed.body).toMatchObject({ status: "failed", failureReason: "http_500" });
    expect(gateway.calls).toHaveLength(1); // a plain 500 is not retried (only 429/502/503/504)

    gateway.mode = "approve";
    const ok = await http().post("/payments").send({ orderId, amountCents: 700 }).expect(201);
    expect(ok.body).toMatchObject({ id: failed.body.id, status: "approved", attempts: 2 });
    expect(new Set(gateway.calls.map((c) => c.reference))).toEqual(new Set([failed.body.id]));
  });

  it("times out a hanging gateway instead of hanging the caller", async () => {
    gateway.mode = "hang";
    const started = Date.now();
    const res = await http()
      .post("/payments")
      .send({ orderId: order(), amountCents: 300 })
      .expect(502);
    expect(res.body.failureReason).toBe("timeout_or_network");
    expect(Date.now() - started).toBeLessThan(2000); // 2 attempts x 300 ms + backoff
  });

  it("charges once when the same order is paid concurrently", async () => {
    gateway.delayMs = 200;
    const orderId = order();
    const [a, b] = await Promise.all([
      http().post("/payments").send({ orderId, amountCents: 900 }),
      http().post("/payments").send({ orderId, amountCents: 900 }),
    ]);
    expect([a.status, b.status].sort()).toEqual([201, 409]);
    expect(gateway.calls).toHaveLength(1);
  });

  it("validates input", async () => {
    await http().post("/payments").send({ orderId: "", amountCents: 0 }).expect(400);
    await http().get("/payments/not-a-uuid").expect(400);
  });
});
