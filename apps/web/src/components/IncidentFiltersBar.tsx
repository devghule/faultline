import type { IncidentFilters, IncidentStatus } from "@/types/incident";

const STATUSES: (IncidentStatus | "")[] = ["", "open", "investigating", "resolved"];

interface Props {
  value: IncidentFilters;
  onChange: (next: IncidentFilters) => void;
}

export function IncidentFiltersBar({ value, onChange }: Props) {
  return (
    <form
      className="filters"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
      }}
    >
      <label>
        Status
        <select
          value={value.status ?? ""}
          onChange={(e) => {
            onChange({
              ...value,
              status: (e.target.value || undefined) as IncidentStatus | undefined,
            });
          }}
        >
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s || "all"}
            </option>
          ))}
        </select>
      </label>
      <label>
        Service
        <input
          value={value.service ?? ""}
          placeholder="payment-service"
          onChange={(e) => {
            onChange({ ...value, service: e.target.value || undefined });
          }}
        />
      </label>
      <label>
        Search
        <input
          type="search"
          value={value.q ?? ""}
          placeholder="Title contains…"
          onChange={(e) => {
            onChange({ ...value, q: e.target.value || undefined });
          }}
        />
      </label>
    </form>
  );
}
