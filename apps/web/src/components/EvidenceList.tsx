import { Sparkline } from "@/components/Sparkline";
import type { Evidence, EvidenceKind } from "@/types/incident";
import { formatNumber } from "@/utils/format";

const SECTIONS: { kind: EvidenceKind; title: string }[] = [
  { kind: "deploy", title: "Deploys" },
  { kind: "metric_window", title: "Metrics" },
  { kind: "trace_sample", title: "Traces" },
  { kind: "log_sample", title: "Logs" },
];

interface MetricData {
  summary?: { unit?: string; last?: number; max?: number; changed?: boolean };
  points?: [number, number][];
}

function EvidenceBody({ item }: { item: Evidence }) {
  // Telemetry is untrusted: it is only ever rendered as text (React escapes it).
  if (item.kind === "metric_window") {
    const data = item.data as MetricData;
    const s = data.summary ?? {};
    return (
      <div className="metric">
        <Sparkline points={data.points ?? []} />
        <span>
          last {formatNumber(s.last ?? 0, s.unit)} · max {formatNumber(s.max ?? 0, s.unit)}
        </span>
        {s.changed && <span className="changed">changed</span>}
      </div>
    );
  }
  if (item.kind === "log_sample") {
    const lines = (item.data.lines as { ts: number; line: string }[] | undefined) ?? [];
    return (
      <pre className="logs">
        {lines.slice(0, 8).map((l) => (
          <span key={l.ts}>{l.line + "\n"}</span>
        ))}
      </pre>
    );
  }
  if (item.kind === "trace_sample") {
    const d = item.data as { trace_id?: string; duration_ms?: number; match?: string };
    return (
      <p className="mono">
        {d.match} · {d.trace_id} · {String(d.duration_ms ?? "?")} ms
      </p>
    );
  }
  return null;
}

export function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  if (evidence.length === 0) return <p className="empty">Collecting evidence…</p>;
  return (
    <div className="evidence">
      {SECTIONS.map(({ kind, title }) => {
        const items = evidence.filter((e) => e.kind === kind);
        if (items.length === 0) return null;
        return (
          <section key={kind}>
            <h3>
              {title} <span className="count">{items.length}</span>
            </h3>
            <ul>
              {items.map((item) => (
                <li
                  key={item.id}
                  id={`evidence-${item.id}`}
                  className={`evidence-item ${item.kind}`}
                >
                  <div className="evidence-head">
                    <span>{item.title}</span>
                    <code className="evidence-id" title="Evidence ID">
                      {item.id.slice(0, 8)}
                    </code>
                    {item.link && (
                      <a href={item.link} target="_blank" rel="noreferrer noopener">
                        Open in Grafana
                      </a>
                    )}
                  </div>
                  <EvidenceBody item={item} />
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
