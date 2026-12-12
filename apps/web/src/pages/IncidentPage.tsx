import { Link, useParams } from "react-router";

import { EvidenceList } from "@/components/EvidenceList";
import { HypothesesPanel } from "@/components/HypothesesPanel";
import { ResolveButton } from "@/components/ResolveButton";
import { ServiceGraphView } from "@/components/ServiceGraphView";
import { SimilarIncidents } from "@/components/SimilarIncidents";
import { StatusBadge } from "@/components/StatusBadge";
import { Timeline } from "@/components/Timeline";
import { useMe } from "@/hooks/useAuth";
import { useEvidence, useIncident, useServiceGraph, useTimeline } from "@/hooks/useIncidents";
import { isGuest } from "@/types/auth";
import { formatDateTime, formatDuration } from "@/utils/format";

export function IncidentPage() {
  const { id = "" } = useParams();
  const incident = useIncident(id);
  const timeline = useTimeline(id);
  const evidence = useEvidence(id);
  const graph = useServiceGraph(id);
  const me = useMe();

  if (incident.isPending) return <p role="status">Loading incident…</p>;
  if (incident.isError) return <p role="alert">Incident not found.</p>;
  const i = incident.data;

  return (
    <article className="incident">
      <Link to="/">← All incidents</Link>
      <header className="incident-head">
        <h1>{i.title}</h1>
        <StatusBadge status={i.status} />
        {i.status !== "resolved" && !isGuest(me.data) && <ResolveButton incidentId={i.id} />}
      </header>
      <p className="meta">
        {i.services.join(", ")} · opened {formatDateTime(i.opened_at)} ·{" "}
        {formatDuration(i.opened_at, i.resolved_at)}
        {i.resolved_by && ` · resolved by ${i.resolved_by}`} · {i.firing_count} of {i.alert_count}{" "}
        alerts firing
      </p>
      <HypothesesPanel
        incidentId={i.id}
        evidence={evidence.data ?? []}
        readOnly={isGuest(me.data)}
      />
      <div className="grid">
        <section className="panel">
          <h2>Service graph</h2>
          {graph.data ? (
            <ServiceGraphView graph={graph.data} />
          ) : (
            <p role="status">Loading graph…</p>
          )}
        </section>
        <section className="panel">
          <h2>Timeline</h2>
          {timeline.data ? (
            <Timeline events={timeline.data} />
          ) : (
            <p role="status">Loading timeline…</p>
          )}
        </section>
      </div>
      <SimilarIncidents incidentId={i.id} />
      <section className="panel">
        <h2>Evidence</h2>
        {i.evidence_failures.length > 0 && (
          <p role="alert" className="evidence-incomplete">
            Evidence incomplete: {i.evidence_failures.join(", ")} could not be queried. Missing
            evidence from these sources proves nothing.
          </p>
        )}
        {evidence.data ? (
          <EvidenceList evidence={evidence.data} />
        ) : (
          <p role="status">Loading evidence…</p>
        )}
      </section>
    </article>
  );
}
