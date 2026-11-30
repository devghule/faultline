import { describe, expect, it } from "vitest";

import { mergeLines } from "../src/inventory/inventory.service.js";

describe("mergeLines", () => {
  it("sums quantities of duplicate SKUs", () => {
    expect(
      mergeLines([
        { sku: "A", qty: 1 },
        { sku: "B", qty: 2 },
        { sku: "A", qty: 3 },
      ]),
    ).toEqual([
      { sku: "A", qty: 4 },
      { sku: "B", qty: 2 },
    ]);
  });
});
