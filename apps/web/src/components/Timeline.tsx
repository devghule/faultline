import type { TimelineEvent } from "@/types/incident";
import { formatTime } from "@/utils/format";

const LABELS: Record<TimelineEvent["kind"], string> = {
  alert_firing: "Alert",
  alert_resolved: "Resolved",
  deploy: "Deploy",
  metric_change: "Metric",
  status_change: "Status",
  investigation: "AI",
};

export function Timeline({ events }: { events: TimelineEvent[] }) {
  if (events.length === 0) return <p className="empty">No events yet.</p>;
  return (
    <ol className="timeline">
      {events.map((e) => (
        <li key={e.id} className={`event event-${e.kind}`}>
          <time dateTime={e.at}>{formatTime(e.at)}</time>
          <span className="event-kind">{LABELS[e.kind]}</span>
          <span className="event-title">{e.title}</span>
          {e.service && <span className="event-service">{e.service}</span>}
        </li>
      ))}
    </ol>
  );
}
