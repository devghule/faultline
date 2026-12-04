import { describe, expect, it } from "vitest";
import { z } from "zod";

import { backoffDelay, isIgnoredPath, parseEnv, ZodValidationPipe } from "../src/index.js";

describe("isIgnoredPath", () => {
  it.each(["/healthz", "/readyz", "/chaos", "/chaos/faults", "/chaos/faults/abc?x=1"])(
    "ignores %s",
    (p) => {
      expect(isIgnoredPath(p)).toBe(true);
    },
  );
  it.each(["/orders", "/chaosmonkey", "/items/healthz-kit", undefined])("keeps %s", (p) => {
    expect(isIgnoredPath(p)).toBe(false);
  });
});

describe("backoffDelay", () => {
  it("grows exponentially and stays within the jitter window", () => {
    expect(backoffDelay(3, 100, () => 0.999)).toBe(799);
    expect(backoffDelay(3, 100, () => 0)).toBe(0);
  });
});

describe("parseEnv", () => {
  const schema = z.object({ PORT: z.coerce.number().int().positive() });
  it("coerces valid values", () => {
    expect(parseEnv(schema, { PORT: "8081" })).toEqual({ PORT: 8081 });
  });
  it("fails with a readable message", () => {
    expect(() => parseEnv(schema, {})).toThrow(/PORT/);
  });
});

describe("ZodValidationPipe", () => {
  const pipe = new ZodValidationPipe(z.object({ qty: z.number().int().positive() }));
  it("returns parsed data", () => {
    expect(pipe.transform({ qty: 2 })).toEqual({ qty: 2 });
  });
  it("rejects invalid input with issues", () => {
    expect(() => pipe.transform({ qty: -1 })).toThrow(/Validation failed/);
  });
});

describe("PinoNestLogger", () => {
  it("drops Nest startup lines that mention the fault-switch routes", async () => {
    const { PinoNestLogger } = await import("../src/index.js");
    const lines: string[] = [];
    const fake = { info: (_: unknown, msg: string) => lines.push(msg) } as never;
    const nest = new PinoNestLogger(fake);
    nest.log("Mapped {/chaos/faults, POST} route", "RouterExplorer");
    nest.log("ChaosModule dependencies initialized", "InstanceLoader");
    nest.log("Mapped {/orders, POST} route", "RouterExplorer");
    expect(lines).toEqual(["Mapped {/orders, POST} route"]);
  });
});

describe("requestJson failure accounting", () => {
  it("throws UpstreamUnavailableError when every attempt times out", async () => {
    const { createServer } = await import("node:http");
    const server = createServer(() => {
      /* never answers */
    });
    await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
    const { port } = server.address() as { port: number };
    const { requestJson, UpstreamUnavailableError } = await import("../src/index.js");
    await expect(
      requestJson(`http://127.0.0.1:${String(port)}/x`, {
        timeoutMs: 100,
        retries: 1,
        baseDelayMs: 1,
      }),
    ).rejects.toBeInstanceOf(UpstreamUnavailableError);
    server.closeAllConnections();
    server.close();
  });
});
