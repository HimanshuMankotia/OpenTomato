# OpenTomato evidence checklist

Audited December 27, 2026 IST against the Tomato Round 2 brief. The brief assigns 100 base points to eight categories and 30 shared bonus points without individual feature weights. The ranges below map evidence to the published totals. The organizer scores the hidden tests and walkthrough.

## Final production exercise

The [December 27 fixed-pacing comparison](TEST_RESULTS.md#live-fixed-pacing-dispatch-on-december-27) on `59ae51d` measured 119.888 s from the GitHub runner and 120.646 s from Windows. Both verified all 300 timelines, 200 unique assignments, zero duplicate assignments and peak rider load two. The walkthroughs below describe earlier releases.

The production API on `8e8cbe4` passed the signed order walkthrough using the exact contest webhook value. The altered raw body returned 401 and the replay returned 409. The nearest offer was observed after 0.57 s. The replacement was observed after 31.21 s from READY. The expired claim was rejected, SSE ETA moved from 270 to 98 seconds, and the delivery completed. Evaluator actors were issued with evaluation enabled. Successful token issuance exercises the server guards requiring a JWT key of at least 32 characters and separate signing keys. The Vercel production environment lists the required variables as hidden. The database responded during the test.

The uniform 300-order, 100-rider run recorded 200 distinct assignments and 100 waiting orders. Rider load peaked at two and occupancy violations were zero. The driver sent 2,456 GPS updates at 470 ms p95. All 300 orders reached READY. The server took 120.393 s from first PLACED through last READY, and the Windows client acknowledged the final response in **120.704 s** against a 120 s target, with zero retries or hedges. An [earlier same-region run](BENCHMARKS.md#hosted-client-comparison) finished in 119.760 s. The outcome is sensitive to the network and the judge's result remains unverified.

After the health fix at `601349d`, the same Windows client repeated 300 orders with the simulator's default deadline-aware pacing, 100 moving riders and hedging disabled. It finished in **114.274 s**, with 200 unique assignments, 100 waiting and zero occupancy violations. It recovered 36 socket timeouts on reused connections during a shared eight-second window. Retries covered 17 location updates, 14 offer polls, two order creates, one acceptance, one payment and one status change. The burst affected unrelated routes. Its exact network cause was unverified. GPS p95 was 1,162 ms and READY-to-accept p95 was 2,457 ms. The two pacing modes produced different arrival patterns.

The hosted support evaluation handled all 100 questions with grounded test-order facts. Intent selection scored 81/100 overall, with 31/40 English, 26/30 Hindi and 24/30 Hinglish. Both required prompts passed. Measured p95 was 412.453 ms. The signed walkthrough exercised moving, assigned-order support as well as ETA. The unpaid evaluation bank measures intent routing and fact consistency.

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

## Bonus evidence

| Feature | December 27 hosted result |
| --- | --- |
| Batching | Both orders delivered. The modelled route changed from 1,445.54 m separate to 889.56 m shared (38.46%). Support and tracking exposed only the viewer's own delay information. Both freshness and promise boundary cases kept the jobs independent. |
| Surge-aware assignment | At critical local pressure, the worker expanded to 6 km and offered to a rider 4,453 m away. A separate non-surge assignment used a rider 111 m away. |
| Rate limiting | Support returned 429 on request 17 with a positive Retry-After. The remaining delivery completed during throttling. Shared limits and actor isolation are also covered by the integration tests. |

## Interactive evidence

[Run the four dispatch scenarios](https://opentomato.vercel.app/live.html) and open Engineering View. The delivery covers M2, M5, test payment and grounded support. Offer expiry and simultaneous READY calls illustrate M4, while the shared route shows the batching policy and its timing margins. The [browser test](../tests/browser/live.cjs) checks these isolated small runs. The official concurrency workload and scoring remain separate.

## Exact contract

The [schema regression](../tests/test_delivery.py) pins the methods and paths. The actor response contains riders, restaurants and customers with IDs and signed tokens, plus capacity for riders. Offer polling defaults to offer_id and order_id. A signed payment covers the exact raw bytes. Order views include id, status and numeric total. The support registry uses get_order_status, get_rider_location, get_current_eta, get_order_timeline and classify_delivery_delay. The supplied mandatory section names the endpoint and questions without prescribing additional model tool names.

## Submission gates

- The public origin is `HimanshuMankotia/OpenTomato`. The history has genuine commits on Dec 21, 22, 23, 24, 25 and 27 IST. Both author and committer timestamps are preserved.
- GitHub reports repository creation at 14:40:57 IST on Dec 21, after the supplied midnight start. The [organizer's public timeline](https://acciojob.com/aiopen) confirms the Round 2 dates. Exact organizer portal rules and acceptance are judge-side.
- The README includes setup, environment and login instructions, test commands, feature status, measured evidence, known limitations and AI usage. The architecture includes component, entity and dispatch diagrams, concurrency, recovery and scaling.
- Fresh Chrome sessions exercised all four roles, the public judge login, private operations isolation and session revocation. Physical phone GPS remains unverified. The [hosted availability workflow](https://github.com/HimanshuMankotia/OpenTomato/actions/workflows/demo-availability.yml) checks the live service through January 31. Future uptime remains subject to free-tier limits.
- The release health check now reports failure when a required migration is missing. A rollback can retain newer additive migrations. Use a known-good Vercel deployment and recheck health, auth, queues and signed payment before relying on the rollback.
- The migration fix passed 103 PostgreSQL tests [in CI](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51994377547). Health verified the complete production schema, and the [availability check](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51994521180) passed. The previous Vercel release was still Ready when inspected.
- Use the [production alias](https://opentomato.vercel.app). The [Singapore comparison](DEPLOYMENT_GEOGRAPHY.md) used isolated data and separate signing credentials. The production evaluator configuration remains in Virginia.
- See [the work calendar](REVIEW.md). The participant must explicitly authorize submission.
