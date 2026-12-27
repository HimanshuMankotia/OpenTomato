# Test evidence

The original measurements below were taken December 21, 2026. Dated follow-ups use the same repository scripts. The organizer's hidden simulator runs separately.

## Live fixed-pacing dispatch on December 27

The [production API](https://opentomato.vercel.app/docs) ran the same simulator before and after the READY change. Each run used 300 orders, 100 moving riders with two slots each, one kitchen, one launch every 400 ms and hedging disabled. Timing starts at the first scheduled launch and ends when the client receives the last READY response. The script then checks each order's persisted timeline and rider assignment. Riders retain their slots for this test, so 200 simultaneous assignments fill the fleet.

| Live client and application revision | Final READY acknowledgement | Server first PLACED to last READY | Unique assignments / searching | Peak load / capacity violations | Transport retries |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Windows before, 57dc90e](benchmarks/windows-57dc90e.json) | 120.743 s | 120.439 s | 200 / 100 | 2 / 0 | 0 |
| [Windows after, 59ae51d](benchmarks/windows-59ae51d.json) | 120.646 s | 120.338 s | 200 / 100 | 2 / 0 | 0 |
| [GitHub-hosted Ubuntu, 59ae51d](benchmarks/actions-59ae51d.json) | **119.888 s** | 119.778 s | 200 / 100 | 2 / 0 | 0 |

The [independent runner](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/52104232684) met the deadline by 112 ms against the same deployment after the Windows run finished. Both clients verified every order's assignment history with zero duplicates. The runner location of the organizer's simulator is unknown. The [manual benchmark workflow](../.github/workflows/live-dispatch.yml) checks the time limit and capacity counts separately.

**The original Windows client still missed by 646 ms.** The final order launched at 119.601 s and needed 1,045 ms to complete four sequential HTTPS requests. Handler timings totalled 55.2 ms. The remaining time includes transport, platform and client overhead. The run finished 97 ms earlier, while checkout p95 rose from 1,412 to 1,650 ms and READY handler p95 rose from 258.9 to 262.6 ms. One before-and-after pair does not establish a general latency improvement.

The ordinary READY path now uses a guarded SQL update to lock the paid, accepted order and insert the event and job. It waits for broker acknowledgement before commit. Across 220 local orders the profiler counted two application SQL calls for READY including quota, bringing the four-request checkout to five. All 114 regression tests passed locally and [in CI](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/52103925068), including competing READY requests, acceptance still in flight, worker rollback and lost broker acknowledgement.

Run with the evaluation webhook fixture in the environment.

```sh
uv run python -m scripts.simulate --url https://opentomato.vercel.app --orders 300 --riders 100 --seconds 120 --uniform --no-hedge --lat 12.971 --lng 77.594
```

## December 27 evaluator review fixes

Before these changes, the hosted fixed-arrival run on `25f532a` took 120.885 s through the final READY acknowledgement. It recovered 72 socket timeouts. The last launch at 119.609 s left 391 ms for four sequential requests. There were 200 unique assignments, 100 searches and zero capacity violations. These measurements predate the [live follow-up](#live-fixed-pacing-dispatch-on-december-27).

Local PostgreSQL 19 passed 46 focused tests in 29.84 s. These covered concurrent payment visibility, quota, role and checkout validation, geographic wakeups, delivered-offer retries and support. The generated OpenAPI document matched all 27 paths and schemas on `25f532a`. The [SQL profiler](../scripts/profile_backend.py) counted one SQL call per paid acceptance over 220 samples. Two short loopback simulations used eight orders, two kitchens and three riders each. Both finished with six assignments and two searches. The persistent pool reused 51 connections across 59 sends. The fresh control used 59 new connections. These runs check instrumentation and invariants only.

| Local support set | Previous tool choices correct | Revised | Revised TestClient p95 |
| --- | ---: | ---: | ---: |
| [Development questions](../tests/data/support_100.json) | 81/100 | 100/100 | 19.224 ms |
| [Separate questions](../tests/data/support_holdout.json) | 36/45 | 42/45 | 19.249 ms |

The second set was written and scored before changing the router. It has 15 questions per language, with 14 correct in each. The original 100 informed development. Both sets are synthetic and exercise unpaid orders. Timings exclude public network latency. Both required prompts selected the expected tools and the API returned consistent authorized facts across all 145 requests.

The full local retest passed 112 tests in 50.02 s on PostgreSQL 19. Ruff and browser JavaScript syntax checks passed. With fixed arrival spacing and no hedging, the local simulator acknowledged all 300 orders through READY in 119.639 s. The server recorded 119.612 s from first PLACED to last READY. The 100 moving riders held 200 unique assignments and 100 orders remained searching. Peak load was two, with zero capacity violations and zero transport retries. Checkout p95 was 159 ms and READY-to-accept p95 was 1,151 ms. This run used loopback and local workers. See the [subsequent production measurements](#live-fixed-pacing-dispatch-on-december-27) for fixed pacing on the public deployment.

## December 27 marketplace

At `66632c7` the [marketplace browser test](../tests/browser/market.cjs) passed locally and on Vercel. Five separate Chrome contexts used the customer, two restaurants, rider and private admin accounts. The customer saw five kitchens in each of Bengaluru, Mumbai, Delhi and Hyderabad, then 20 in the combined list. A dish search narrowed the map to one pin. The checkout response priced one Ghee podi dosa at ₹145. The paid ticket appeared at the chosen kitchen and the second kitchen's inbox stayed separate.

The rider received an in-app offer and simulated payout, then accepted. Browser checks matched both Google Maps link destinations to the order coordinates before and after pickup. The customer received PICKED UP and DELIVERED through SSE. Operations showed the final delivery event. The test checked page width at 390 px and used browser-controlled GPS. A physical journey and external turn-by-turn guidance remain untested.

Local PostgreSQL 19 passed 104 tests in 47.34 seconds. The [marketplace regression](../tests/test_market.py) covers price tampering, empty carts, distance, closure, old menu revisions, seed replay after edits, idempotent checkout retries and admin-only monitoring. The original private custom-order flow still completed with ETA changing from 433 to 124 seconds. The initial workflow had a YAML indentation error before job startup. The follow-up corrects both JavaScript checks.

## December 27 browser checks

Tested [32694d4](https://github.com/HimanshuMankotia/OpenTomato/commit/32694d4) on Vercel in fresh Chrome contexts without GitHub or Vercel sign-in. Local PostgreSQL 19 passed 102 tests in 63.46 s including spent refresh token reuse, family revocation and hashed storage.

- [Login](../tests/browser/login.cjs) passed for all private roles including the admin delay report. Each pre-logout bearer was rejected after sign-out. The public judge opened demos and received 403 on the operations API. The seven-day refresh cookie was HttpOnly, Secure, SameSite Strict and scoped to `/api/account`. Reload rotated it. Access lifetime was 600 seconds.
- [Three workspaces](../tests/browser/role-flow.cjs) completed a paid test delivery. After a controlled browser GPS change, the customer saw live ETA fall from 433 to 135 seconds and then saw DELIVERED. The local run measured 433 to 125 seconds. Physical phone movement remains unverified.
- The [signed evaluator](../scripts/walkthrough.py) passed independently of browser login, including ownership, idempotency, payment gate, tamper and replay checks, expired offer rejection, reassignment, support and delivery. Offers were observed at 1.46 and 32.01 seconds. SSE reported 270 and 98 seconds.
- Locally the [paired rider](../tests/browser/pairing.cjs) recovered a dropped GPS upload. Two viewers agreed after reconnect. [Earlier-stop privacy](../tests/browser/earlier.cjs) and comparison replay at 390 and 1366 px passed. After accounting for the required session rotation, the guide test confirmed no preview order writes and successful cancellation at 320, 390 and 1440 px.

| Hosted public judge scenario | Observed behavior |
| --- | --- |
| Delivery, 35 s | Assignment in 3.19 s. Four support tools, four streamed drop-off fixes, ETA 153 to 60 s |
| Expiry, 50 s | Expired after 30.25 s, late claim returned 409, next rider accepted from 649 m |
| Capacity, 23 s | Two independent occupied slots, third order assigned 0.88 s after release |
| Batch, 20 s on retry | First provisioning request timed out after 15 s. A fresh run delivered both orders. Estimated distance fell from 1,763.93 to 1,075.92 m, a modelled 39% saving |

The successful runs recorded one assignment per order. The timeout did not establish whether the first fleet was created. All four local public-login scenarios also passed with fault injection. These small checks do not repeat the 300-order benchmark.

## December 25, 2026 · Dispatch lab

**Connection recovery.** On the first deployment, `4f40048`, GitHub Actions passed [99 tests in 11.98 seconds](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51703825631). A reused connection reset during the static check. All eight checked assets matched on fresh connections. The first hosted full delivery finished in 32 s. The capacity and timeout browser checks stopped with a generic connection or response error. Independent repetitions both passed, including a 30.22 s expiry and a 0.97 s release-to-assignment interval. The initial failures did not establish the exact failed hop or request. The independent signed walkthrough, capacity, surge, privacy and both time limit checks passed.

The follow-up introduces bounded recovery. In the local browser test, the server committed order creation, payment, READY and offer acceptance before the test discarded each response. The first stream and one GPS upload also failed. The delivery finished in 31 s with a single payment call, one assignment event and four streamed drop-off fixes. The other scenarios passed including a batch serving B before A. Local PostgreSQL 19 passed 99 tests in 26.77 s. Real packet loss can still stop a run if the server state cannot be confirmed.

The [live browser test](../tests/browser/live.cjs) ran on local PostgreSQL 19 with four workers and fresh Chrome contexts. The browser sent real HTTP requests and checked SSE, terminal history, redaction and layout at phone and desktop widths. No device GPS was requested. The following are individual local observations, including simulated movement and browser waits.

| Scenario | Width | Elapsed | Evidence |
| --- | ---: | ---: | --- |
| Full delivery | 1366 px | 30 s | First tracking request deliberately dropped. After reconnect, assignment took 1.022 s from READY. Four support tools, four confirmed drop-off fixes and ETA 139 to 60 s before delivery |
| Offer timeout | 390 px | 38 s | First offer expired after 30.03 s. Original acceptance returned 409 OFFER_EXPIRED and the second rider accepted from 590 m |
| Capacity race | 320 px | 18 s | Three overlapping READY requests, two independent assignments, one SEARCHING. The waiting order was assigned 0.94 s after release. Three delivered with one assignment each |
| Smart batch | 1024 px | 17 s | Modelled 1,621.70 m separate and 1,062.89 m together, 34.46% saved. Freshness margins 1,490 and 1,327 s, promise margins 2,090 and 1,927 s, required minimum 60 s |

Local fault tests also rejected an out-of-range pickup, displayed the seven-second retry hint on an injected 429, stopped a run without further browser events, checked that a new run received another rider identity and withheld success after a simulated payment 503. Real browser checks also passed for the original guide, cancellation, pairing, lost GPS upload, SSE reconnect, earlier-stop privacy and comparison. PostgreSQL passed 99 tests in 24.36 s including the new rider-only order projection and cross-customer denial. Dependency audits reported no known vulnerabilities.

## December 25, 2026 · Release checks

Local PostgreSQL 19 passed 98 tests in 37.11 seconds. Four browser exercises covered the [guide and cancellation](../tests/browser/overview.cjs), [paired rider and SSE recovery](../tests/browser/pairing.cjs), [stop privacy](../tests/browser/earlier.cjs) and [seeded comparisons](../tests/browser/comparison.cjs). The guide and sample stops sent zero application writes. An idle ten-minute browser clock advance produced no further health requests. The first browser test counted unrelated traffic outside the app. Restricting that assertion to the application's origin confirmed only two writes at checkout, provisioning and order creation.

The [privacy test](../tests/test_delivery.py) verified that another customer's request never reached the stubbed model. A valid request sent no order ID, customer ID, customer token, restaurant ID or pickup latitude as model context. The stub returned false delivery prose. The reply was rendered from the unpaid order instead. This checks server-supplied context. A user can still type personal information into the question.

The [overload tests](../tests/test_bonus.py) admitted five of 24 parallel requests against a five-token test bucket. Excess GPS from one rider returned 429 and a retry hint while a second rider's fix succeeded. With one optional slot held, four support and four analytics requests returned 503 with retry hints. A separate order still reached delivery, then support recovered.

The [offline evaluation](../scripts/evaluate_decisions.py) scored the local classifier on 25 additional English questions. It got 5/5 status and 4/5 in each of location, ETA, delay and history. The misses were a request to locate the person bringing food, an ETA request mentioning an order, a question about what was holding dinner up and a timeline request mentioning delivery. Both required phrases pass their own tests. This sample measures tool selection only.

For the forecast, each synthetic replay generated 300 READY times with 12 riders and seed 42. I discarded the partial final bin and appended six empty five-minute bins to model a lull. Each prediction used at most six earlier completed bins. Both algorithms were scored on the same covered targets. Errors are mean absolute errors in orders per five minutes.

| Arrival pattern | Covered / total | Exponential smoothing | Repeat previous count |
| --- | ---: | ---: | ---: |
| Steady | 81 / 85 | 0.538 | 0.519 |
| Rush | 19 / 23 | 3.311 | 2.211 |
| Opposite drops | 64 / 68 | 1.285 | 1.531 |

The simpler reference won on two patterns. The forecast stays advisory. Actual dispatch uses current waiting orders and fresh available slots. These generated sequences do not measure future demand in a real city.

The [geography report](DEPLOYMENT_GEOGRAPHY.md) includes both failed Jio deadlines and all the comparison settings. The UI release leaves the dispatch worker, payment contract, evaluation simulator and region configuration unchanged.

## December 24, 2026 · Checkout pipeline and connection controls

The [latest backend release](https://github.com/HimanshuMankotia/OpenTomato/commit/bb35992) passed 97 tests locally on PostgreSQL 19 and [97 tests on PostgreSQL 17](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51438501834). The new quota test verifies that a rejected create writes no order and shares its budget with evaluation checkout. Existing concurrent READY and lost publication acknowledgement tests passed with the pipelined write. The fixed local profile counted eight application SQL calls through READY, down from nine.

The [same-region hosted benchmark](BENCHMARKS.md#10-where-the-tcp-stall-occurs) finished through the last READY acknowledgement in 119.760 s. Windows finished in 120.768 s. Both used the original uniform pacing and no hedging, completed every order and produced 200 unique assignments without exceeding rider capacity. Windows controls showed failures on established flows while other connections to the same endpoints remained active. The failing hop remains unverified.

## December 24, 2026 · Order writes and uniform pacing

The [checkout release](https://github.com/HimanshuMankotia/OpenTomato/commit/656d2e1) passed 96 tests on local PostgreSQL 19 in 25.75 seconds and [PostgreSQL 17 in CI](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51435304318) in 10.20 seconds. [New regression tests](../tests/test_backend.py) compared create, ACCEPTED and READY responses with immediate reads. Sixteen concurrent READY requests produced one success, one job, one publication and one event. A late payment on a cancelled order produced one review event and kept the order unpaid. The existing concurrent checkout, webhook and lost queue acknowledgement checks also passed.

On the [fixed local workload](BENCHMARKS.md#9-checkout-through-ready) SQL calls through READY fell from 14 to 9 per new order. On a [Vercel build client](BENCHMARKS.md#hosted-client-comparison), the last response arrived at 119.778 s. The previous build measured 120.029 s. Both runs used uniform pacing, no hedges, 300 orders, 100 moving riders, a separate HTTPS client and the production API. Both verified 200 unique assignments, 100 waiting orders, maximum load two and zero retries. GPS p95 changed from 91 to 102 ms. The build probe was removed in 839ed61, which has the same tree as the measured release.

On the [Windows repeat](BENCHMARKS.md#windows-repeat-on-the-same-release) using the same code, the last response arrived at 120.711 s. All 36 socket timeouts recovered on ordinary retries. The same correctness checks passed. GPS p95 rose from 1,052 to 1,482 ms. Thirty more fixes took over one second, including 14 additional retries.

## December 24, 2026 · Forecast evidence and geographic reserve

On deployed revision 5d846c2 the hosted bonus walkthrough observed a 4,453 m expanded offer, a 111 m standard offer, an estimated 38.46% shared trip saving and a private additional delay. Support rate limiting returned 429 on request 17. The four independent deliveries completed. The hosted comparison ran at 1366 and 390 pixels. Physical phone GPS remains unverified.

All 93 tests passed locally on PostgreSQL 19 in 26.30 seconds. The coverage regression used three waiting orders and two slots shared by the destination and donor circles. The shared slots could serve the destination. The donor could lend only after those slots were removed from its supply count and the remaining slots covered its own demand, error and spare. Two READY arrivals in the same historical interval produced no forecast. Moving one arrival to a distinct interval enabled the forecast. Existing regressions exercised both drop orders and the normal and extended radius limits.

The offline 30-run route lab reproduced 900.68 delivery km per 300 orders for solo trips, 964.80 for blind consecutive pairing and 688.50 for optimal guarded pairing in groups of ten. Blind pairing exceeded the added-delay limit in 3,798 of 4,500 attempts. The independent fleet replay reproduced the 30-seed distance and wait trade-off, plus the [opposite-demand counterexample](BENCHMARKS.md#mean-of-30-runs-per-policy). These are synthetic estimates. The browser comparison passed at desktop and mobile widths with two seeds and wider search toggled.

The production build now applies migrations without running a load test. The single-use Vercel build probe and its extra runtime dependency were removed after the probe commit. The configured live migration sequence ends at `003_fleet_due.sql`.

## December 23, 2026 · GPS and transport evidence

The [fleet deadline release](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51346879856) passed 93 tests locally and in CI, including mixed-priority job repair, GPS rollback on publication failure and expiry of the one-second database connection check. The hosted build confirmed the index was valid. In two [Windows traces](BENCHMARKS.md#8-tcp-stalls-and-gps-latency) all 144 failed attempts across four waves showed TCP retransmission timeouts. GPS p95 on the optimized release measured 1,052 ms including startup and retries, compared with 15.1 ms inside successful application calls.

## December 23, 2026 - Backend workload

The local PostgreSQL 19 suite passed 90 tests in 22.80 seconds, including [five new checks](../tests/test_backend.py) for admission, grouped demand, candidate pruning and rollback. The [fixed workload](BENCHMARKS.md#6-backend-query-cost) used 31.4% fewer application SQL calls. The client and transport are unchanged for this comparison.

The hosted control at 0e88d4f used 300 orders, 100 riders, uniform launches over 120 seconds and no hedging. All 300 reached READY. The last launch was at 119.605 s and the last acknowledgement at 120.848 s. A single socket timeout occurred on a validation read after that interval and recovered on retry. Of 200 assigned orders, READY to first offer measured 98.91 ms at median and 145.47 ms at p95 in the order timelines. The remaining 100 orders were searching with all slots held.

The [deployed backend](https://github.com/HimanshuMankotia/OpenTomato/commit/13c0887) passed [90 tests on PostgreSQL 17](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51337433105) in 7.48 s. A separate local comparison checked 120 geographic queries on a varied fleet with stale fixes, expired attempts, mixed occupancy, repeated pickups and historical arrivals. The two versions agreed on pressure, forecasts and all 1,325 ranked entries, including distances and free slots.

Both [uniform hosted repeats](BENCHMARKS.md#7-uniform-hosted-backend-comparison) preserved all order and capacity assertions. Their last READY responses arrived at 125.122 s and 120.793 s. The first recorded zero retries. The second recovered 36 socket timeouts. Vercel recorded only successful worker callbacks in a five-second slice of that stall.

Hosted checks on 13c0887 verified the local and public OpenAPI documents were equal. The signed walkthrough observed offers after 0.82 and 30.90 s, rejected late acceptance, reassigned, streamed ETA from 270 to 98 seconds and finished delivery. Surge at 4,453 m, ordinary matching at 111 m, both route time limits, support throttling during delivery and independent slot release passed. Chrome tests checked GPS upload recovery, two SSE viewers, customer stop privacy and the comparison at widths of 1,366 and 390 pixels. These used simulated locations.

## December 23, 2026 - Hosted benchmark recovery

Two hosted 300-order runs with 100 moving riders completed through the final READY response in 117.483 s and 119.754 s. Both kept 200 distinct assignments, 100 waiting orders and at most two jobs per rider. Neither had a socket timeout. The first used 54 delayed duplicates. The second needed none. The [diagnostic and controls](BENCHMARKS.md#5-why-36-requests-timed-out) explain the changed arrival schedule and the uncertainty about network failures. The final driver passed 85 local tests including [scheduler and real socket tests](../tests/test_simulator.py).

## December 23, 2026 - Algorithm verification

The combined build passed 78 isolated tests. The [algorithm checks](BENCHMARKS.md#rider-selection-after-switching-to-a-heap) cover nearest-rider ordering, lock fallback and the exact matching optimum. The final local 300-order run finished through READY in 119.65 seconds with 200 distinct assignments, 100 searching, no retries and no capacity violations. The [browser comparison](../tests/browser/comparison.cjs) passed at 1,366 and 390 pixels.

## December 23, 2026 - Comparison and hosted verification

The [benchmarks](BENCHMARKS.md) include synthetic policies under identical arrivals, the before-and-after database checks and the hosted release evidence. On [e65c000](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51175670951) all 65 CI tests passed in 6.17 s. Hosted independent-slot, surge, freshness, promise, customer privacy, 429 recovery, browser reconnect, late-offer, signed-payment and SSE checks passed. A hosted browser trial had a fetch error and passed with a fresh cohort.

The hosted 300-order, 100-rider test observed 200 unique assignments, 100 searching, maximum occupancy two, zero duplicate assignments and 36 recovered socket timeouts. Database intake spanned 119.604 seconds. The last READY response arrived at 120.79 seconds. The integrated local build with the comparison and staffing endpoints completed the same workload through last READY in 119.66 seconds without retries.

## December 23, 2026 · Per-order delivery budgets

The [time and custody suite](../tests/test_deadlines.py) and existing regressions passed locally with PostgreSQL 19. All 65 tests passed in 14.89 seconds. The [planner checks](../tests/test_routing.py) cover each meal at the reserve boundary, a missing clock and a feasible reversed stop order. Integration checks change PLACED and READY timestamps only in an isolated database. They verify independent acceptance when one meal has too little time, including when the time budget changes after the offer.

### Same local workload before and after

Each [simulator](../scripts/simulate.py) run used a fresh local PostgreSQL 19 database, four workers, one kitchen, 100 moving riders and 300 orders over 120 seconds. Each rider held both accepted orders through the final checks. The database was queried independently for occupancy and assignments.

| Observation | Baseline `f80352e` | First timing trial | After the lock fix |
| --- | ---: | ---: | ---: |
| Database intake span | 119.585 s | 119.591 s | 119.593 s |
| Through last READY response | 119.65 s | 119.65 s | 119.66 s |
| Distinct assignments / waiting | 200 / 100 | 200 / 100 | 200 / 100 |
| Maximum rider load / shared pairs | 2 / 100 | 2 / 100 | 2 / 100 |
| GPS writes | 2,432 | 2,433 | 2,434 |
| GPS request p95 | 47 ms | 44 ms | 66 ms |
| READY request to acceptance p95 | 1,052 ms | 1,070 ms | 1,075 ms |
| Client retries | 0 | 2 | 0 |

The timing trial exposed two PostgreSQL deadlocks. An acceptance held its order while waiting for a rider. A worker held that rider while referencing the same order through the proposed partner foreign key. Retries recovered both requests. The worker now skips a locked partner before writing that link. A regression holds the first order lock and checks that a second reservation still succeeds with a 500 ms lock timeout. The final trial showed no retries. It measured slightly higher latency than the baseline. One run per revision does not establish a general performance trend or a production throughput guarantee.

### Customer disclosure

The [two-customer mobile check](../tests/browser/earlier.cjs) used real API orders and separate browser contexts, each with only its own customer credentials. The later customer saw one extra minute in tracking and the earlier stop in support. The first customer saw no earlier-stop notice. After the first delivery, the second view cleared its notice through SSE. The [paired rider regression](../tests/browser/pairing.cjs) also passed after a viewer disconnect and a lost GPS upload. These tests use synthetic coordinates. Physical GPS behavior remains unverified.

## December 23, 2026 · Dispatch policies

The [integrated suite](../tests/test_bonus.py) passed 47 tests on isolated PostgreSQL 19 in 15.47 s. Coverage includes 100 compatible and 100 opposing destination pairs, the three-minute delay bound, two-pickup planning under an explicit switch, radius limits, concurrent acceptance, cancellation, ownership, replenishment and GPS quota isolation. With the optional-work permit held, support returned 503 with a retry hint while the payment, acceptance and delivery flow still succeeded. The three-context browser test also verified the Dispatch panel after pairing and before interrupting connectivity.

The local [bonus exercise](../scripts/bonus.py) recorded two waiting orders and zero free local slots. The search expanded to 6 km, reached a rider at 4,453 m and later selected the rider at 111 m. The shared delivery estimate was 889.56 m versus 1,445.54 m separately, a 38.46% reduction with 60 s of extra wait. Support returned 429 with Retry-After on request 16. Delivery then succeeded.

During development, a separate local HTTP run submitted 300 orders in 119.66 s with 100 moving riders, 2,434 GPS writes, 200 distinct assignments, maximum load two and 100 still searching. The GPS p95 was 116 ms and READY-to-accept p95 was 1,102 ms. One disconnected request was retried. No duplicate assignment or capacity violation was observed. This run preceded integration of the final daily tracking changes.

### Offline route comparison

Run `uv run python -m scripts.route_lab --runs 30 --seed 42`. Each run generates 300 synthetic destinations between 1 and 5 km from a common restaurant. Each policy receives the same 9,000 orders. The comparison uses the application travel model and assumes riders at pickup.

| Policy | Mean distance per 300 orders | Reduction from individual trips |
| --- | ---: | ---: |
| Individual trips | 900.68 km | 0% |
| Always pair consecutive orders | 964.80 km | −7.12% |
| Apply the planner to consecutive pairs | 859.23 km | 4.60% |
| Greedily choose compatible pairs from sets of ten | 691.55 km | 23.22% |

Unconditional pairing exceeded the three-minute delay threshold 3,798 times. The pooled comparison selected 2,965 pairs with maximum modeled extra time 180 seconds. Setting `--group-size 2` reduced the pooled benefit to 4.60%. This offline experiment omits road traffic, contention, arrivals over time and rider repositioning. Its pooled result is not a production savings claim. Live dispatch does not wait for a pool of ten.

## December 23, 2026 · Independent capacity and reconnects

The earlier daily release [1752f76](https://github.com/HimanshuMankotia/OpenTomato/commit/1752f76) passed [27 CI tests](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/51139062589) and the hosted independent-slot and three-browser checks. The hosted walkthrough and bonus exercise initially hit connection resets when run together. Both passed serially on new fleets. First and replacement offers appeared at 0.58 and 31.43 seconds. Live SSE ETA changed from 270 to 98 seconds. Late acceptance, forged signatures and replays were rejected. The connection resets remain unexplained.

The [local regression tests](../tests/test_delivery.py) passed with PostgreSQL 19, with 27 pytest cases in 17.19 seconds. The candidate OpenAPI document matched production revision `c5f331d` across all 15 operations and 15 component schemas. The pinned Python runtime and both npm dependency audits reported no known vulnerabilities.

| Check | Observed result |
| --- | --- |
| Second slot | With one slot occupied, six orders competed for the other. One received an offer. Twenty-four attempts to accept it left two distinct active slots and two assignments in total. Both orders tracked the same GPS fix independently. Completing the first released one slot. This passed for different restaurants and for a rider already carrying a pickup. |
| Route links | Incompatible destinations had no batch or stop number. Cancelling a partner removed its link from the pending offer response. Compatible pairs still received stop numbers. |
| Deadlines | The early search callback requested the rounded-up time remaining on the database clock. The worker ignored superseded deadlines, rolled back on a lost expiry publication acknowledgement and produced one offer after retries. Duplicate immediate GPS signals still recovered work under a simulated queue delay. |
| Fix order and authorization | The newest of 24 concurrent, out-of-order GPS updates survived. Replay, older and future-dated fixes left the snapshot unchanged. Unauthenticated, other-customer and rider access to the customer stream returned 401, 404 and 403 respectively. |
| [Browser test](../tests/browser/pairing.cjs) | Three local Chrome contexts shared a delivery. One viewer disconnected and saw a paused ETA. The rider recovered a blocked upload without a second tap. The connected viewer received movement. The disconnected viewer caught up on reconnect with the same coordinates and history. Both saw delivery. Support passed with no page exceptions. Positions came from controlled browser geolocation. Physical phone testing remains open. |
| Keys and support | Short or reused JWT keys were rejected. Simulated gateway timeout and invalid tool selection fell back to local routing. |

The [simulator](../scripts/simulate.py) ran locally with four workers, 300 orders, 100 riders, 12 restaurant identities sharing the test center and 120 seconds of pacing. The last READY response arrived at 119.66 seconds. Database intake spanned 119.588 seconds. All 100 riders accepted orders from two different restaurants. SQL found 200 assignments for 200 distinct orders, 100 waiting jobs, zero accepted batch links and no more than two active slots per rider. The client observed 2,436 GPS writes, GPS p95 of 70 ms, READY-to-accept p95 of 1,043 ms and zero transport retries. The [smaller capacity exercise](../scripts/capacity.py) also completed all three deliveries locally.

The production evaluation API created a test identity visible on Neon's free default branch. No expiration was listed for that branch. The check establishes current connectivity. Service availability through January 31, 2027 depends on future usage, quotas and account status.

## December 22, 2026 · Dispatch recovery

The [PostgreSQL regression suite](../tests/test_delivery.py) and other pytest checks passed locally on PostgreSQL 19, with 19 tests in 7.09 seconds. The previous [GitHub run for `1c63353`](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/50776384868) passed 14 tests. The local OpenAPI document matched the deployed `1c63353` document exactly across all 15 operations and 15 component schemas.

| Injected fault or race | Observed result |
| --- | --- |
| Broker receives READY but the acknowledgement is lost | The caller received 503. The order stayed ACCEPTED with no job or READY event. A retry produced one offer. |
| Worker process exits after reserving a slot and writing the event, before commit | PostgreSQL rolled back both writes. The job remained due. Twenty-four concurrent deliveries produced one offer, one event and one expiry wakeup. |
| Early expiry callback, then loss of its retry | The consumer requested redelivery. A valid GPS fix from the rider whose only slot had expired recovered the overdue job. Racing the old and recovered messages yielded one replacement offer. The old rider received 409. |
| A worker holds one job lock while another fleet also has overdue work | Repair skipped the locked job and the other fleet. Two recovered jobs competed for one rider slot. Only one received an offer. |
| A duplicate callback for a parked search, then an old GPS fix and 12 concurrent fresh requests | The search stayed parked until fresh GPS. Exactly one wakeup was published. |

These tests capture queue sends locally and use real database transactions. The expiry test changes timestamps only in the isolated test database. No production workers were interrupted.

The separate [300-order simulation](../scripts/simulate.py) used a fresh local PostgreSQL 19 database, four worker threads and 100 simulated riders. Intake spanned 119.604 seconds by database timestamps. The last READY response arrived at 119.68 seconds. SQL confirmed 200 assignments for 200 distinct orders, 100 outstanding jobs and at most two active slots per rider. There were 2,436 GPS writes, a 62 ms GPS p95, a 1,079 ms READY-to-accept p95 and no transport retries. This measures local contention. The hosted timings below come from the earlier deployment.

Gitleaks again flagged only the historical radius setting described below. The pinned runtime dependency audit and both npm audits reported no known vulnerabilities.

### Hosted follow-up for `c5f331d`

[GitHub Actions](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/50871627489) passed 19 tests in 4.31 seconds on PostgreSQL 17. Vercel served the matching public revision. The signed walkthrough saw offers at 0.58 and 31.26 seconds, rejected late acceptance, confirmed reassignment and observed the live ETA fall from 270 to 98 seconds. The bonus exercise checked a 4,453 m surge offer, a 111 m regular offer, two-stop delivery and HTTP 429 on support request 16. Two clean Chrome contexts completed pairing, GPS tracking, delivery and support without personal sign-in or browser exceptions.

## Full dispatch cohort

A Windows client paced one new order every 0.4 seconds. A single restaurant served 100 customers and 100 riders. Each rider held two slots. All orders had compatible destinations. Riders sent synthetic positions and accepted offers but did not complete deliveries during this test. The API verified signed payment events. The simulator checked the final order view and counted RIDER_ASSIGNED events per order. The deployed service used Git revision `95c790e` for the hosted load run. The test client included the transport retry patch in this repository.

| Observation | Local PostgreSQL 19, four worker threads | Hosted Vercel + Neon PostgreSQL 17 |
| --- | ---: | ---: |
| Distinct orders | 300 | 300 |
| Accepted assignments | 200 | 200 |
| Still searching | 100 | 100 |
| Maximum simultaneous load | 2 | 2 |
| Duplicate assignments observed | 0 | 0 |
| GPS writes reported by the client | 2,435 | 2,457 |
| GPS request p95 | 38 ms | 981 ms |
| READY request start to acceptance p95 | 1,041 ms | 2,356 ms |
| Start through last READY response | 119.66 s | 120.66 s |

Neon independently reported 300 distinct order IDs, 300 READY rows, 200 assignment rows for 200 distinct orders, 100 outstanding jobs, maximum active slot occupancy two and 100 second orders paired. The interval from first to last order creation was 119.59 seconds. From the first creation to last status update was 120.39 seconds. The 95th percentile between the recorded READY event and first offer insertion for orders with offers was 133.9 ms. Those timestamps measure database work and queue delay, not the complete client round trip. The last status acknowledgement exceeded 120 seconds by 0.66 seconds.

The database cross-check is reproducible on a specific cohort with a bound fleet UUID. Use a private SQL client. No test tokens or personal data are included.

```sql
WITH cohort AS (SELECT * FROM orders WHERE fleet = $1),
active AS (
  SELECT f.* FROM offers f JOIN cohort o ON f.order_id=o.id
  WHERE f.state IN ('PENDING','ACCEPTED')
),
confirmed AS (SELECT a.* FROM assignments a JOIN cohort o ON a.order_id=o.id)
SELECT count(*) AS orders,
       count(DISTINCT id) AS unique_orders,
       EXTRACT(epoch FROM max(created_at)-min(created_at)) AS intake_seconds,
       (SELECT count(*) FROM confirmed) AS assignments,
       (SELECT count(DISTINCT order_id) FROM confirmed) AS unique_assignments,
       (SELECT max(n) FROM (SELECT count(*) n FROM active GROUP BY rider_id) loads) AS max_load,
       (SELECT count(*) FROM dispatch_jobs j JOIN cohort o ON j.order_id=o.id) AS queued,
       (SELECT count(*) FROM active WHERE batch_with IS NOT NULL) AS paired,
       (SELECT percentile_cont(.95) WITHIN GROUP (ORDER BY EXTRACT(epoch FROM f.created_at-e.at)*1000)
        FROM active f JOIN events e ON f.order_id=e.order_id AND e.event='READY') AS offer_p95_ms
FROM cohort;
```

## Hosted regression on revision 8cf5bf9

The [GitHub Actions run](https://github.com/HimanshuMankotia/OpenTomato/actions/runs/50775711142) completed with 13 tests passing on PostgreSQL 17. The production deployment served this revision from public main.

- The signed walkthrough observed the nearest offer at 0.86 s and the second at 31.61 s. After pickup, the streamed estimate fell from 270 to 98 seconds. The status and delay questions selected the expected local tools. When no delay reason was known, the response said so.
- The [bonus exercise](../scripts/bonus.py) first excluded a rider 4,453 m away, then admitted the same rider under surge. The next offer was 111 m away. The two orders had stop numbers 1 and 2. Both reached delivery. The sixteenth support call in the minute returned 429.
- A fresh 1440-pixel Chrome session opened the public site and rendered 15 Swagger operations. A second 390-pixel session opened the private rider pairing link with no personal login. The browser test waited for the customer view to show the new position transmitted from the rider view, then verified delivery and the answer to the status question. No browser exception occurred. The test uses controlled browser coordinates and reads the QR's pairing URL without touching the system clipboard.

## Other checks and limits

- Initial local runs using a different HTTP transport reported 2.69 s and 3.00 s GPS p95. The current aiohttp driver reduced local contention. Saturated riders also skip waking waiting work on GPS updates.
- A smaller hosted run assigned 12 orders to six riders, two each. The first full hosted attempt lost a Windows socket at 259 orders. The next cohort completed with 36 client socket-timeout retries and no duplicate acceptance. The client preserves request keys, signed bytes and event IDs, then checks ambiguous state changes by reading the order. Transport latency remains a risk. The tests do not establish 24-hour availability or city-wide sustained throughput.
- On the initial Vercel deployment, [the signed walkthrough](../scripts/walkthrough.py) observed the first offer at 0.63 s and replacement at 31.41 s from READY request start. The original rider received 409 after timeout. An SSE stream changed from 270 to 98 seconds after a nearer fix. Cross-customer access, unpaid acceptance, modified payment body and replay all failed as expected.
- [PostgreSQL tests](../tests/test_delivery.py) include 100 concurrent duplicate creates, 50 payment submissions, 50 worker calls on one order, 50 accept attempts and 30 orders contending for two slots. Tests explicitly move timestamps in the isolated database to exercise deadlines. The hosted walkthrough waits in real time.
- The first 13 pytest cases also passed locally. [GitHub Actions](https://github.com/HimanshuMankotia/OpenTomato/actions) uses PostgreSQL 17. Check the run for the intended commit before submission.
- Browser verification used Chrome in a clean, nonpersistent context at desktop and phone widths, including the full creation-to-delivery journey with a browser-provided test fix. This does not prove physical phone motion, background tracking or traffic prediction.
- Gitleaks 8.30.1 scanned all reachable Git history. A generic API key rule matched the non-secret text `RADIUS_METERS=3000` following an empty field in the initial `.env.example`. The historical line was verified and history was preserved. No actual credential was found. The current template quotes the empty value. The pinned Python runtime audit and frontend dependency audit returned no known vulnerabilities.

See [README](../README.md) for commands. Test cohorts are isolated and do not supply riders to visitor orders.
