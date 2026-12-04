import { describe, expect, it } from "vitest";

import { layoutGraph } from "@/utils/graphLayout";

describe("layoutGraph", () => {
  it("places callers left of callees and survives cycles", () => {
    const pos = layoutGraph(
      {
        nodes: ["a", "b", "c"].map((id) => ({ id, involved: true, firing: 0 })),
        edges: [
          { source: "a", target: "b" },
          { source: "b", target: "c" },
          { source: "c", target: "a" },
        ],
      },
      600,
      200,
    );
    expect(pos.size).toBe(3);
    expect(pos.get("a")?.x).toBeLessThan(pos.get("b")?.x ?? 0);
  });
});
