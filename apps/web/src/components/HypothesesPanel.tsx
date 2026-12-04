import { HttpError } from "@/lib/http";
import {
  useHypothesisFeedback,
  useLatestInvestigation,
  useLlmStatus,
  useRerunInvestigation,
} from "@/hooks/useInvestigation";
import type { Evidence } from "@/types/incident";
import type { Hypothesis, Investigation } from "@/types/investigation";
import { formatTime } from "@/utils/format";

function focusEvidence(id: string) {
  const el = document.getElementById(`evidence-${id}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("highlight");
  window.setTimeout(() => {
    el.classList.remove("highlight");
  }, 2000);
}

function HypothesisCard({
  h,
  incidentId,
  evidenceTitles,
  readOnly,
}: {
  h: Hypothesis;
  incidentId: string;
  evidenceTitles: Map<string, string>;
  readOnly: boolean;
}) {
  const feedback = useHypothesisFeedback(incidentId);
  const vote = (v: 1 | -1) => {
    feedback.mutate({ hypothesisId: h.id, vote: v });
  };
  return (
    <li className="hypothesis">
      <div className="hypothesis-head">
        <span className="rank">#{h.rank}</span>
        <span className="hypothesis-title">{h.title}</span>
        <span className="confidence" title="Model confidence">
          {Math.round(h.confidence * 100)}%
        </span>
      </div>
      <div className="confidence-bar" aria-hidden="true">
        <span style={{ width: `${String(Math.round(h.confidence * 100))}%` }} />
      </div>
      <p className="hypothesis-meta">
        {h.service ?? "unknown service"} · {h.category.replaceAll("_", " ")}
      </p>
      <p className="reasoning">{h.reasoning}</p>
      <div className="citations">
        Evidence:{" "}
        {h.evidence_ids.map((id) => (
          <button
            key={id}
            type="button"
            className="citation"
            title={evidenceTitles.get(id) ?? "evidence"}
            onClick={() => {
              focusEvidence(id);
            }}
          >
            {id.slice(0, 8)}
          </button>
        ))}
      </div>
      {h.next_checks.length > 0 && (
        <ul className="next-checks">
          {h.next_checks.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      )}
      {!readOnly && (
        <div className="feedback" role="group" aria-label="Was this hypothesis right?">
          <button
            type="button"
            aria-pressed={h.my_vote === 1}
            className={h.my_vote === 1 ? "vote active" : "vote"}
            disabled={feedback.isPending}
            onClick={() => {
              vote(1);
            }}
          >
            👍 {h.votes_up}
          </button>
          <button
            type="button"
            aria-pressed={h.my_vote === -1}
            className={h.my_vote === -1 ? "vote active" : "vote"}
            disabled={feedback.isPending}
            onClick={() => {
              vote(-1);
            }}
          >
            👎 {h.votes_down}
          </button>
        </div>
      )}
    </li>
  );
}

function RunStatus({ inv }: { inv: Investigation }) {
  const provider = inv.calls.find((c) => c.ok);
  return (
    <p className="run-status">
      <span className={`badge badge-run-${inv.status}`}>{inv.status}</span>{" "}
      {inv.trigger === "manual"
        ? `re-run by ${inv.requested_by ?? "someone"}`
        : `auto (${inv.trigger})`}
      {inv.finished_at && ` · ${formatTime(inv.finished_at)}`}
      {provider && ` · ${provider.provider}/${provider.model}`}
      {inv.usage.tokens !== undefined && ` · ${String(inv.usage.tokens)} tokens`}
    </p>
  );
}

export function HypothesesPanel({
  incidentId,
  evidence,
  readOnly = false,
}: {
  incidentId: string;
  evidence: Evidence[];
  readOnly?: boolean;
}) {
  const investigation = useLatestInvestigation(incidentId);
  const rerun = useRerunInvestigation(incidentId);
  const llm = useLlmStatus();
  const inv = investigation.data;
  const busy = inv?.status === "queued" || inv?.status === "running";
  const evidenceTitles = new Map(evidence.map((e) => [e.id, e.title]));
  const noProviders = llm.data !== undefined && llm.data.providers.length === 0;

  return (
    <section className="panel hypotheses-panel">
      <div className="panel-head">
        <h2>Likely root causes</h2>
        {!readOnly && (
          <button
            type="button"
            className="button secondary small"
            disabled={busy || rerun.isPending}
            onClick={() => {
              rerun.mutate();
            }}
          >
            {busy ? "Investigating…" : "Re-run"}
          </button>
        )}
      </div>
      {noProviders && (
        <p className="warning" role="alert">
          No AI provider is configured (set GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY).
        </p>
      )}
      {rerun.error instanceof HttpError && rerun.error.status === 409 && (
        <p className="warning">An investigation is already running.</p>
      )}
      {investigation.isPending && <p role="status">Loading analysis…</p>}
      {investigation.isSuccess && inv === null && <p className="empty">No investigation yet.</p>}
      {inv && (
        <>
          <RunStatus inv={inv} />
          {inv.summary && <p className="ai-summary">{inv.summary}</p>}
          {inv.status === "degraded" && <p className="warning">Partial analysis: {inv.error}</p>}
          {inv.status === "failed" && (
            <p className="warning" role="alert">
              Investigation failed: {inv.error}
            </p>
          )}
          {inv.hypotheses.length > 0 && (
            <ol className="hypotheses">
              {inv.hypotheses.map((h) => (
                <HypothesisCard
                  key={h.id}
                  h={h}
                  incidentId={incidentId}
                  evidenceTitles={evidenceTitles}
                  readOnly={readOnly}
                />
              ))}
            </ol>
          )}
          <p className="disclaimer">
            AI-generated hypotheses from read-only evidence. Verify before acting; Faultline never
            changes the system.
          </p>
        </>
      )}
    </section>
  );
}
