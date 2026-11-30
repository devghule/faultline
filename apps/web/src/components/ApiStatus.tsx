import { useHealth } from "@/hooks/useHealth";

export function ApiStatus() {
  const { data, isPending, isError } = useHealth();

  if (isPending) return <p role="status">Checking API…</p>;
  if (isError) return <p role="alert">API unreachable</p>;

  return (
    <p role="status">
      API {data.status} · v{data.version} · {data.env}
    </p>
  );
}
