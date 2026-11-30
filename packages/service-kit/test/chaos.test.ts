import "reflect-metadata";

import { Controller, Get, type INestApplication, Module } from "@nestjs/common";
import { Test } from "@nestjs/testing";
import request from "supertest";
import type { App } from "supertest/types.js";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { ChaosModule, configureApp, FaultRegistry } from "../src/index.js";
import { matchesPath } from "../src/chaos/faults.js";

@Controller()
class DemoController {
  @Get("orders")
  orders(): { ok: true } {
    return { ok: true };
  }
  @Get("items")
  items(): { ok: true } {
    return { ok: true };
  }
}

@Module({
  imports: [ChaosModule.register({ useFactory: () => ({ supported: ["latency", "error_rate"] }) })],
  controllers: [DemoController],
})
class DemoModule {}

const TOKEN = "test-chaos-token-123";
let app: INestApplication;
const http = () => request(app.getHttpServer() as App);
const activate = (body: unknown, token = TOKEN) =>
  http()
    .post("/chaos/faults")
    .set("x-chaos-token", token)
    .send(body as object);

beforeAll(async () => {
  process.env.CHAOS_ENABLED = "true";
  process.env.CHAOS_TOKEN = TOKEN;
  const moduleRef = await Test.createTestingModule({ imports: [DemoModule] }).compile();
  app = configureApp(moduleRef.createNestApplication({ logger: false }));
  await app.init();
});
afterAll(async () => {
  await app.close();
});
afterEach(() => {
  app.get(FaultRegistry).clear();
});

describe("fault-switch API", () => {
  it("requires the token", async () => {
    await activate({ type: "latency", params: { ms: 10 } }, "wrong-token-123456").expect(401);
    await http().get("/chaos/faults").expect(401);
  });

  it("does not exist when chaos mode is off", async () => {
    process.env.CHAOS_ENABLED = "false";
    try {
      await activate({ type: "latency", params: { ms: 10 } }).expect(404);
    } finally {
      process.env.CHAOS_ENABLED = "true";
    }
  });

  it("rejects unsupported fault types and invalid params", async () => {
    await activate({ type: "slow_query", params: { table: "x" } }).expect(400);
    await activate({ type: "latency", params: { ms: -5 } }).expect(400);
  });

  it("lists and stops faults", async () => {
    const created = await activate({ type: "latency", params: { ms: 1 }, duration_s: 60 }).expect(
      201,
    );
    const list = await http().get("/chaos/faults").set("x-chaos-token", TOKEN).expect(200);
    expect(list.body).toHaveLength(1);
    await http()
      .delete(`/chaos/faults/${String(created.body.id)}`)
      .set("x-chaos-token", TOKEN)
      .expect(204);
    await http()
      .delete(`/chaos/faults/${String(created.body.id)}`)
      .set("x-chaos-token", TOKEN)
      .expect(404);
  });
});

describe("injected faults look like real failures", () => {
  it("adds latency only to matching paths", async () => {
    await activate({ type: "latency", params: { ms: 300, path_prefix: "/orders" } }).expect(201);
    let t = Date.now();
    await http().get("/orders").expect(200);
    expect(Date.now() - t).toBeGreaterThanOrEqual(290);
    t = Date.now();
    await http().get("/items").expect(200);
    expect(Date.now() - t).toBeLessThan(150);
  });

  it("returns generic 5xx errors that never mention the fault", async () => {
    await activate({ type: "error_rate", params: { ratio: 1, status: 503 } }).expect(201);
    const res = await http().get("/orders").expect(503);
    expect(res.body).toEqual({ statusCode: 503, message: "Service unavailable" });
    expect(JSON.stringify(res.body) + JSON.stringify(res.headers)).not.toMatch(
      /chaos|fault|inject/i,
    );
  });

  it("leaves probes alone", async () => {
    await activate({ type: "error_rate", params: { ratio: 1 } }).expect(201);
    await http().get("/chaos/faults").set("x-chaos-token", TOKEN).expect(200);
  });
});

describe("FaultRegistry", () => {
  it("expires faults automatically", () => {
    vi.useFakeTimers();
    try {
      const registry = new FaultRegistry();
      registry.add("latency", { ms: 5, jitter_ms: 0 }, 10);
      expect(registry.active("latency")).toHaveLength(1);
      vi.advanceTimersByTime(10_001);
      expect(registry.list()).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("matches path prefixes on segment boundaries", () => {
    expect(matchesPath(undefined, "/anything")).toBe(true);
    expect(matchesPath("/orders", "/orders")).toBe(true);
    expect(matchesPath("/orders", "/orders/123")).toBe(true);
    expect(matchesPath("/orders", "/ordersx")).toBe(false);
  });
});
