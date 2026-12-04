import { Link } from "react-router";

import { useSimilarIncidents } from "@/hooks/useInvestigation";

export function SimilarIncidents({ incidentId }: { incidentId: string }) {
  const similar = useSimilarIncidents(incidentId);
  if (!similar.data || similar.data.length === 0) return null;
  return (
    <section className="panel">
      <h2>Similar past incidents</h2>
      <ul className="similar">
        {similar.data.map((s) => (
          <li key={s.id}>
            <Link to={`/incidents/${s.id}`}>{s.title}</Link>
            <span className="muted"> · {Math.round(s.similarity * 100)}% similar</span>
            {s.root_cause && <p className="muted">Root cause then: {s.root_cause}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}
