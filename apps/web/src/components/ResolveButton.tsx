import { useResolveIncident } from "@/hooks/useIncidents";

export function ResolveButton({ incidentId }: { incidentId: string }) {
  const resolve = useResolveIncident(incidentId);
  return (
    <button
      type="button"
      className="button"
      disabled={resolve.isPending}
      onClick={() => {
        if (
          window.confirm(
            "Mark this incident resolved? Faultline does not change the target system.",
          )
        ) {
          resolve.mutate();
        }
      }}
    >
      {resolve.isPending ? "Resolving…" : "Resolve"}
    </button>
  );
}
