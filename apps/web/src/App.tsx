import { ApiStatus } from "@/components/ApiStatus";

export function App() {
  return (
    <main>
      <h1>Faultline</h1>
      <p>Incident triage copilot. Incidents appear here from M2.</p>
      <ApiStatus />
    </main>
  );
}
