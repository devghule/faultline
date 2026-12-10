# Evaluation methodology

_Built in M4. This page defines the plan so earlier milestones produce the right data._

## Ground truth
The Chaos Lab injects a known fault (type, target service, start time). Each run produces one benchmark incident with a labelled root cause.

## Metrics
| Metric | Definition |
|---|---|
| Top-1 / Top-3 accuracy | Labelled root cause is ranked 1st / in the top 3 |
| Unsupported-claim rate | Share of claims whose cited evidence does not support them |
| Abstention quality | When evidence is weak, does Faultline say "uncertain" rather than guess? |
| Time to first hypothesis | Alert received → first hypothesis shown |
| Cost per investigation | Tokens and tool calls |

All rates are reported with 95% confidence intervals (Clopper-Pearson).

## Baseline
A non-LLM ranker (anomaly score × upstream position in the dependency graph). Faultline must beat it to justify using an LLM.

## CI gate
Evals replay recorded LLM responses. A PR that lowers top-3 accuracy beyond the CI noise threshold fails.

## Recording (free-tier limits, ADR 0012)
`eval-record` runs daily and records at most 60 goldens that have no cassette yet, spread
across faults, and replays the ones already recorded. Runs that fail because every free
provider is rate limited are discarded, never scored as wrong answers. The AI score covers
the recorded goldens and grows each day; the baseline is compared on the same goldens.
