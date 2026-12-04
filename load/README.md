# Load tests (#97)

| Script | What it proves | Pass when |
| --- | --- | --- |
| `capacity.js` | How much order traffic the target system takes before p95 or errors break | p95 `create_order` < 800 ms, errors < 2% |
| `alert-storm.js` | Faultline's webhook survives 500 alerts in ~1 min, half of them resends | p95 < 500 ms, 0 failed requests, alerts stored once each (`SELECT count(*) FROM alerts` = 250) |

```sh
task up                                     # local stack
k6 run -e PEAK_RPS=100 load/capacity.js
k6 run -e WEBHOOK_TOKEN=$ALERT_WEBHOOK_TOKEN load/alert-storm.js
```

Results are recorded in `docs/case-study.md`. Numbers from the Oracle A1 node replace the
local ones at launch (#100).
