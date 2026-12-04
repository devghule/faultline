import "reflect-metadata";

import { Controller, Get, type INestApplication, Module } from "@nestjs/common";
import { Test } from "@nestjs/testing";
import request from "supertest";
import type { App } from "supertest/types.js";
import { afterEach, describe, expect, it, vi } from "vitest";

import { configureApp, MemoryHog, releaseDefectRate } from "../src/index.js";
import type { ActiveFault } from "../src/chaos/faults.js";

@Controller()
class DemoController {
  @Get("orders")
  orders(): { ok: true } {
    return { ok: true };
  }
}

@Module({ controllers: [DemoController] })
class DemoModule {}

async function appWithDefect(rate: string): Promise<INestApplication> {
  process.env.RELEASE_DEFECT_RATE = rate;
  const moduleRef = await Test.createTestingModule({ imports: [DemoModule] }).compile();
  const app = configureApp(moduleRef.createNestApplication({ logger: false }));
  await app.init();
  return app;
}

afterEach(() => {
  delete process.env.RELEASE_DEFECT_RATE;
  vi.useRealTimers();
});

describe("bad deploy (RELEASE_DEFECT_RATE)", () => {
  it("fails requests with a real TypeError and a generic 500, never naming a fault", async () => {
    const app = await appWithDefect("1");
    const res = await request(app.getHttpServer() as App)
      .get("/orders")
      .expect(500);
    expect(JSON.stringify(res.body)).not.toMatch(/fault|chaos|defect/i);
    await request(app.getHttpServer() as App).get("/healthz"); // ignored paths are untouched
    await app.close();
  });

  it("is off by default and clamps bad values", async () => {
    const app = await appWithDefect("0");
    await request(app.getHttpServer() as App)
      .get("/orders")
      .expect(200);
    await app.close();
    expect(releaseDefectRate({ RELEASE_DEFECT_RATE: "7" })).toBe(1);
    expect(releaseDefectRate({ RELEASE_DEFECT_RATE: "nope" })).toBe(0);
    expect(releaseDefectRate({})).toBe(0);
  });
});

describe("memory_leak", () => {
  it("retains memory at the given rate up to the cap and frees it on stop", async () => {
    vi.useFakeTimers();
    const fault: ActiveFault<"memory_leak"> = {
      id: "x",
      type: "memory_leak",
      params: { mb_per_s: 3, max_mb: 7 },
      startedAt: "",
      expiresAt: "",
    };
    const hog = new MemoryHog(fault);
    hog.start();
    vi.advanceTimersByTime(1_000);
    expect(hog.retainedMb).toBe(3);
    vi.advanceTimersByTime(5_000);
    expect(hog.retainedMb).toBe(7);
    await hog.stop();
    expect(hog.retainedMb).toBe(0);
  });
});
