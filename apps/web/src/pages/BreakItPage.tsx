import { Link } from "react-router";

import { useBreakSomething, useDemoStatus } from "@/hooks/useDemo";
import { mmss, useCountdown } from "@/hooks/useCountdown";
import { useIncidentList } from "@/hooks/useIncidents";
import { HttpError } from "@/lib/http";

function refusal(error: unknown): string | null {
  if (!(error instanceof HttpError)) return error ? "Something went wrong." : null;
  if (error.status === 409) return "Something is already broken. Watch it below.";
  if (error.status === 429) return "Cooling down, or you have used your 3 tries this hour.";
  return "The demo could not reach the target system.";
}

export function BreakItPage() {
  const status = useDemoStatus();
  const breakIt = useBreakSomething();
  const active = status.data?.active ?? null;
  const left = useCountdown(active?.ends_at);
  const cooldown = useCountdown(status.data?.cooldown_until);
  const incidents = useIncidentList({ status: "open" });
  const latest = incidents.data?.pages[0]?.items[0];

  if (status.isPending) return <p role="status">Loading the demo…</p>;
  if (!status.data?.enabled)
    return <p className="empty">The live demo is not enabled on this instance.</p>;

  const blocked =
    active !== null || cooldown > 0 || status.data.remaining_for_you === 0 || breakIt.isPending;

  return (
    <article className="break-it">
      <h1>Break something</h1>
      <p className="lead">
        Pick a fault. It hits the live target system (orders, payments, inventory under constant
        load) for 5 minutes. Faultline does not know what you picked: it sees only alerts and
        telemetry, opens an incident, collects evidence and ranks likely root causes.
      </p>

      {active ? (
        <section className="panel active-fault" aria-live="polite">
          <h2>
            Broken now: {active.title} <span className="countdown">{mmss(left)} left</span>
          </h2>
          <p>
            Alerts take about 1–2 minutes to fire.{" "}
            {latest ? (
              <>
                Faultline has opened <Link to={`/incidents/${latest.id}`}>{latest.title}</Link>.
              </>
            ) : (
              "Waiting for Faultline to open an incident…"
            )}
          </p>
        </section>
      ) : cooldown > 0 ? (
        <p className="warning">The system is recovering. Next fault in {mmss(cooldown)}.</p>
      ) : null}

      {refusal(breakIt.error) && (
        <p className="warning" role="alert">
          {refusal(breakIt.error)}
        </p>
      )}

      <ul className="fault-menu">
        {status.data.menu.map((f) => (
          <li key={f.id} className="panel">
            <h3>{f.title}</h3>
            <p>{f.description}</p>
            <p className="muted">Expect: {f.expect}</p>
            <button
              type="button"
              className="button"
              disabled={blocked}
              onClick={() => {
                breakIt.mutate(f.id);
              }}
            >
              Break it
            </button>
          </li>
        ))}
      </ul>
      <p className="muted">
        One fault at a time for everyone, 5 minutes each, {status.data.remaining_for_you} of 3 tries
        left for you this hour. Faults stop on their own.
      </p>
    </article>
  );
}
