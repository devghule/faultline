import { Link } from "react-router";

import { StatusBadge } from "@/components/StatusBadge";
import type { IncidentSummary } from "@/types/incident";
import { formatDateTime, formatDuration } from "@/utils/format";

export function IncidentTable({ incidents }: { incidents: IncidentSummary[] }) {
  if (incidents.length === 0) return <p className="empty">No incidents match these filters.</p>;
  return (
    <table className="incidents">
      <thead>
        <tr>
          <th>Status</th>
          <th>Incident</th>
          <th>Services</th>
          <th>Alerts</th>
          <th>Opened</th>
          <th>Duration</th>
        </tr>
      </thead>
      <tbody>
        {incidents.map((i) => (
          <tr key={i.id}>
            <td>
              <StatusBadge status={i.status} />
            </td>
            <td>
              <Link to={`/incidents/${i.id}`}>{i.title}</Link>
              <span className={`severity severity-${i.severity}`}>{i.severity}</span>
            </td>
            <td>{i.services.join(", ")}</td>
            <td>
              {i.firing_count} firing / {i.alert_count}
            </td>
            <td>{formatDateTime(i.opened_at)}</td>
            <td>{formatDuration(i.opened_at, i.resolved_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
