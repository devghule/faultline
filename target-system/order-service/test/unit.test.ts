import { describe, expect, it } from "vitest";

import { mergeLines } from "../src/orders/orders.service.js";

describe("mergeLines", () => {
  it("sums duplicate SKUs", () => {
    expect(
      mergeLines([
        { sku: "A", qty: 1 },
        { sku: "A", qty: 2 },
      ]),
    ).toEqual([{ sku: "A", qty: 3 }]);
  });
});
