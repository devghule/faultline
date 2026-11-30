import "reflect-metadata";

import { configureApp } from "@faultline/service-kit";
import type { INestApplication } from "@nestjs/common";
import { Test } from "@nestjs/testing";
import request from "supertest";
import type { App } from "supertest/types.js";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { AppModule } from "../src/app.module.js";
import type { Config } from "../src/config.js";
import { GatewayService } from "../src/gateway.js";

const config = (overrides: Partial<Config> = {}): Config => ({
  PORT: 0,
  SERVICE_NAME: "payment-gateway-mock",
  SERVICE_VERSION: "test",
  LOG_LEVEL: "silent",
  GATEWAY_LATENCY_MS: 0,
  GATEWAY_JITTER_MS: 0,
  GATEWAY_DECLINE_RATE: 0,
  ...overrides,
});

describe("GatewayService", () => {
  it("approves, declines by rate, and is idempotent per reference", async () => {
    const svc = new GatewayService(config({ GATEWAY_DECLINE_RATE: 0.5 }));
    const declined = await svc.charge(
      { reference: "r1", amountCents: 100, currency: "INR" },
      () => 0.1,
    );
    expect(declined.result).toMatchObject({ status: "declined", declineReason: "card_declined" });
    const approved = await svc.charge(
      { reference: "r2", amountCents: 100, currency: "INR" },
      () => 0.9,
    );
    expect(approved.result.status).toBe("approved");
    const replay = await svc.charge(
      { reference: "r1", amountCents: 100, currency: "INR" },
      () => 0.9,
    );
    expect(replay).toEqual({ result: declined.result, replay: true });
  });
});

describe("POST /charge", () => {
  let app: INestApplication;
  const http = () => request(app.getHttpServer() as App);

  beforeAll(async () => {
    process.env.GATEWAY_LATENCY_MS = "0";
    process.env.GATEWAY_DECLINE_RATE = "0";
    const moduleRef = await Test.createTestingModule({ imports: [AppModule] }).compile();
    app = configureApp(moduleRef.createNestApplication({ logger: false }));
    await app.init();
  });
  afterAll(async () => {
    await app.close();
  });

  it("returns 201 for a new charge and 200 for a replay", async () => {
    const first = await http()
      .post("/charge")
      .send({ reference: "ord-1", amountCents: 500 })
      .expect(201);
    expect(first.body).toMatchObject({ reference: "ord-1", status: "approved" });
    const again = await http()
      .post("/charge")
      .send({ reference: "ord-1", amountCents: 500 })
      .expect(200);
    expect(again.body).toEqual(first.body);
  });

  it("rejects invalid charges", async () => {
    await http().post("/charge").send({ reference: "", amountCents: -1 }).expect(400);
  });
});
