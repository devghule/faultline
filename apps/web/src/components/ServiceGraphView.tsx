import type { ServiceGraph } from "@/types/incident";
import { layoutGraph } from "@/utils/graphLayout";

const W = 640;
const H = 260;
const R = 26;

export function ServiceGraphView({ graph }: { graph: ServiceGraph }) {
  if (graph.nodes.length === 0) return <p className="empty">No service graph data yet.</p>;
  const pos = layoutGraph(graph, W, H);
  return (
    <svg
      className="graph"
      viewBox={`0 0 ${String(W)} ${String(H)}`}
      role="img"
      aria-label="Service dependency graph"
    >
      <defs>
        <marker
          id="arrow"
          viewBox="0 0 10 10"
          refX="10"
          refY="5"
          markerWidth="7"
          markerHeight="7"
          orient="auto"
        >
          <path d="M0,0 L10,5 L0,10 z" className="graph-arrow" />
        </marker>
      </defs>
      {graph.edges.map(({ source, target }) => {
        const a = pos.get(source);
        const b = pos.get(target);
        if (!a || !b) return null;
        const len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
        const [dx, dy] = [(b.x - a.x) / len, (b.y - a.y) / len];
        return (
          <line
            key={`${source}->${target}`}
            x1={a.x + dx * R}
            y1={a.y + dy * R}
            x2={b.x - dx * (R + 2)}
            y2={b.y - dy * (R + 2)}
            className="graph-edge"
            markerEnd="url(#arrow)"
          />
        );
      })}
      {graph.nodes.map((n) => {
        const p = pos.get(n.id);
        if (!p) return null;
        const cls = n.firing > 0 ? "node-firing" : n.involved ? "node-involved" : "node-neighbour";
        return (
          <g key={n.id} className={`graph-node ${cls}`}>
            <title>{`${n.id}${n.firing > 0 ? ` (${String(n.firing)} firing)` : ""}`}</title>
            <circle cx={p.x} cy={p.y} r={R} />
            <text x={p.x} y={p.y + R + 16} textAnchor="middle">
              {n.id}
            </text>
            {n.firing > 0 && (
              <text x={p.x} y={p.y + 5} textAnchor="middle" className="node-count">
                {n.firing}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
