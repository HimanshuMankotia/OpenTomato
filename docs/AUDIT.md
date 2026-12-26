# OpenTomato evidence checklist

Browser evidence updated December 27, 2026. The brief assigns 100 base points to eight categories. It describes 30 shared bonus points without individual feature weights. The ranges below are coverage labels for the published totals. The live project and the 20-minute walkthrough each count for half of the round. Only the organizer scores them.

| Coverage | Published points | Verification | Caveat |
| --- | ---: | --- | --- |
| 01–10 · M1 API and auth | 10 | [OpenAPI](https://opentomato.vercel.app/docs), [JWT and errors](../tomato/core.py), role, validation, ownership and endpoint tests | [Public judge access](TEST_RESULTS.md#december-27-browser-checks) covers demos. Operations credentials stay private |
| 11–25 · M2 state and idempotency | 15 | [Order transitions](../tomato/orders.py), 100 copies of one checkout, conflicting key, unpaid and illegal moves, cancellation | Cancellation windows are documented policy choices |
| 26–35 · M3 location | 10 | [GPS upsert](../tomato/tracking.py), [GiST index](../migrations/001_dispatch.sql), stale rider exclusion and old timestamp rejection. Hosted cohort sent 2,457 updates | Measured GPS p95 was 981 ms on the hosted client |
| 36–55 · M4 dispatch | 20 | [Reservation worker](../tomato/dispatch.py), [test results](TEST_RESULTS.md), real expiry, late acceptance rejection, 300 orders with 200 unique active assignments, 100 waiting and max load two | [Uniform client in iad1](BENCHMARKS.md#hosted-client-comparison) finished through READY in 119.778 s, zero timeouts, zero hedges. [Windows measurements](BENCHMARKS.md#8-tcp-stalls-and-gps-latency) exceeded 120 s |
| 56–70 · M5 tracking and ETA | 15 | [SSE](../app.py), [walkthrough](../scripts/walkthrough.py) and [paired browser test](../tests/browser/pairing.cjs). Two viewers recover the same timeline after a disconnect and a dropped GPS upload. Offline test withholds the estimate | Heuristic ETA. Physical road and phone trial pending |
| 71–80 · M6 payment | 10 | [Verifier](../tomato/orders.py), bad signature, expiry, altered raw payload, amount mismatch, concurrent replay and acceptance gate | Required test provider only |
| 81–90 · M7 support | 10 | [Five read-only tools](../tomato/support.py), [classifier tests](../tests/test_support.py), grounded status, unknown-cause handling, stale rider classification and admin delays endpoint | Local English, Hindi and Hinglish classifier. Optional hosted LLM is disabled |
| 91–100 · Engineering | 10 | [CI](https://github.com/HimanshuMankotia/OpenTomato/actions), migration, simulator, deployed [application](https://opentomato.vercel.app), [README](../README.md) and [architecture](../ARCHITECTURE.md) | Verify the five IST dates against [public history](https://github.com/HimanshuMankotia/OpenTomato/commits/main/) |
| G1 | Good to have | [Concurrency integration suite](../tests/test_delivery.py) verifies same-order and last-slot races, worker death, lost callbacks and duplicate retries in PostgreSQL | Isolated DB required. Queue faults are injected locally |
| G2 | Good to have | [Simulator](../scripts/simulate.py) defaults to 200 orders, 100 moving riders. Full run used 300 | Synthetic motion is test-only |
| Batching | Shared +30 | [Pairing logic](../tomato/routing.py), [time and custody checks](../tests/test_deadlines.py), [customer privacy](../tests/browser/earlier.cjs) and [independent slots](../scripts/capacity.py) | Both projected arrivals must fit the configurable simulation targets. Independent jobs remain available |
| Surge | Shared +30 | [Hosted bonus walkthrough](TEST_RESULTS.md) verified a rider at 4,453 m was excluded until local demand increased | [Local demand and free slots](../tomato/pressure.py) control radius. The forecast is advisory |
| Rate limits | Shared +30 | [Hosted support check](TEST_RESULTS.md) verified 15 successful responses and HTTP 429 on request 16 | [Shared token buckets](../tomato/limits.py), concurrency caps for support and analytics, Retry-After and per-address provisioning |

### Interactive evidence

[Run the four dispatch scenarios](https://opentomato.vercel.app/live.html) and open Engineering View. The delivery covers M2, M5, test payment and grounded support. Offer expiry and simultaneous READY calls illustrate M4, while the shared route shows the batching policy and its timing margins. The [browser test](../tests/browser/live.cjs) checks these isolated small runs. The official concurrency workload and scoring remain separate.

## Exact contract

The [schema regression](../tests/test_delivery.py) pins the methods and paths. The actor response contains riders, restaurants and customers with IDs and signed tokens, plus capacity for riders. Offer polling defaults to offer_id and order_id. A signed payment covers the exact raw bytes. Order views include id, status and numeric total. The support registry uses get_order_status, get_rider_location, get_current_eta, get_order_timeline and classify_delivery_delay. The supplied mandatory section names the endpoint and questions without prescribing additional model tool names.

## Submission gates

- Public GitHub and live access verified on Dec 21. Recheck public status, private browser access, secret scans, source SHA, deploy health, CI and all evidence before handoff.
- Both author and commit timestamps through 32694d4 showed commits on Dec 21, 22, 23, 24 and 25 IST, with 4, 1, 9, 8 and 7 commits respectively.
- The supplied brief gives December 21, 2026 at midnight IST as the start. GitHub reports repository creation at 14:40:57 IST the same day.
- Use the [production alias](https://opentomato.vercel.app). The [Singapore comparison](DEPLOYMENT_GEOGRAPHY.md) used isolated data and separate signing credentials. The production evaluator configuration remains in Virginia.
- See [the work calendar](REVIEW.md). The participant must explicitly authorize submission.
