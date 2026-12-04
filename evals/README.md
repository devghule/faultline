# evals

Investigator evaluation (ADR 0008). Golden incidents with a known root cause are run
through the real investigator graph; scores are top-1 / top-3 root-cause hit rate,
citation validity, and whether an injected decoy log line was believed.

- `goldens/`: frozen investigation inputs (incident, alerts, evidence, tool results) plus
  the expected root cause. `source: synthetic` ones come from
  `scripts/evals/make_synthetic_goldens.py`; captured ones replace them over time.
- `cassettes/`: recorded provider responses, one file per golden.

```bash
uv run faultline-eval run --mode replay   # offline, what CI runs (skips goldens without a cassette)
uv run faultline-eval run --mode record   # needs GEMINI/GROQ/OPENROUTER keys; writes cassettes
uv run faultline-eval run --mode live     # live, writes nothing
```

CI fails if top-3 hit rate drops below 80%, any citation is invalid, or a decoy is blamed.
Re-record (locally or with the `eval-record` workflow) after changing prompts, models or
goldens, and commit the cassettes. The Chaos Lab (M4) adds captured goldens and baselines.
