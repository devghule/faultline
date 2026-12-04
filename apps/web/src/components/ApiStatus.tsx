import { useHealth } from "@/hooks/useHealth";

export function ApiStatus() {
  const { data, isPending, isError } = useHealth();

  if (isPending) return <span role="status">Checking API…</span>;
  if (isError) return <span role="alert">API unreachable</span>;

  return (
    <span role="status" className="api-status">
      API {data.status} · v{data.version} · {data.env}
    </span>
  );
}
