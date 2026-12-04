import type { ServiceGraph } from "@/types/incident";

export interface PositionedNode {
  id: string;
  x: number;
  y: number;
}

/** Layered layout: callers on the left, callees to the right (longest-path depth). */
export function layoutGraph(
  graph: ServiceGraph,
  width: number,
  height: number,
): Map<string, PositionedNode> {
  const depth = new Map<string, number>(graph.nodes.map((n) => [n.id, 0]));
  for (let i = 0; i < graph.nodes.length; i++) {
    let changed = false;
    for (const { source, target } of graph.edges) {
      const next = (depth.get(source) ?? 0) + 1;
      if (next > (depth.get(target) ?? 0) && next < graph.nodes.length) {
        depth.set(target, next);
        changed = true;
      }
    }
    if (!changed) break;
  }
  const columns = new Map<number, string[]>();
  for (const node of graph.nodes) {
    const d = depth.get(node.id) ?? 0;
    columns.set(d, [...(columns.get(d) ?? []), node.id]);
  }
  const maxDepth = Math.max(0, ...columns.keys());
  const out = new Map<string, PositionedNode>();
  for (const [d, ids] of columns) {
    const x = maxDepth === 0 ? width / 2 : 90 + (d * (width - 180)) / maxDepth;
    ids.forEach((id, i) => {
      out.set(id, { id, x, y: ((i + 1) * height) / (ids.length + 1) });
    });
  }
  return out;
}
