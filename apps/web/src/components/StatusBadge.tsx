import type { IncidentStatus } from "@/types/incident";

export function StatusBadge({ status }: { status: IncidentStatus | "firing" }) {
  return <span className={`badge badge-${status}`}>{status}</span>;
}
