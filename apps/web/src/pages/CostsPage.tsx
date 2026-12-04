import { useCosts } from "@/hooks/useDemo";

const mb = (b: number | null) =>
  b === null ? "unavailable" : `${(b / 1024 / 1024).toFixed(1)} MB`;

export function CostsPage() {
  const costs = useCosts();
  if (costs.isPending) return <p role="status">Loading…</p>;
  if (costs.isError) return <p role="alert">Could not load costs.</p>;
  const { live, free_tiers: tiers } = costs.data;
  const share = live.llm_daily_budget ? live.llm_tokens_today / live.llm_daily_budget : 0;
  return (
    <article>
      <h1>
        Running cost: <span className="cost">₹{costs.data.monthly_cost_inr} / month</span>
      </h1>
      <section className="panel">
        <h2>Live usage</h2>
        <dl className="usage">
          <dt>LLM tokens today</dt>
          <dd>
            {live.llm_tokens_today.toLocaleString()} of {live.llm_daily_budget.toLocaleString()}{" "}
            budget ({Math.round(share * 100)}%)
            <span className="confidence-bar" aria-hidden="true">
              <span style={{ width: `${String(Math.min(100, Math.round(share * 100)))}%` }} />
            </span>
          </dd>
          <dt>Faultline database</dt>
          <dd>{mb(live.faultline_db_bytes)}</dd>
          <dt>Prometheus storage</dt>
          <dd>{mb(live.prometheus_tsdb_bytes)}</dd>
        </dl>
      </section>
      <section className="panel">
        <h2>Free tiers it runs on</h2>
        <table className="incidents">
          <thead>
            <tr>
              <th>Service</th>
              <th>Used for</th>
              <th>Free limit</th>
            </tr>
          </thead>
          <tbody>
            {tiers.map((t) => (
              <tr key={t.service}>
                <td>{t.service}</td>
                <td>{t.use}</td>
                <td>{t.limit}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </article>
  );
}
