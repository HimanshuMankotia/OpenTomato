# Reproduce the dispatch measurements

24 December 2026 · [Run a comparison](https://opentomato.vercel.app/compare.html) · [Full test record](TEST_RESULTS.md) · [Policy and rollout](BONUS.md)

**What the experiments show.** Across 30 generated dinner rushes, pairing alone reduced mean distance per order by 11.4%. Adding wider search shortened waits further, with longer journeys than standard dispatch in 19 of 30 runs. The HTTP tests below separately measure real responses, locks and capacity. No test measures real courier mileage, market share or all-day reliability.

## 1. Identical arrivals, three simulated policies

Use the locked Python environment and default settings. The CLI does not need a running database. The website serves a fixed 48-order, 12-rider experiment and never uses a real order.

```sh
uv sync --locked
uv run python -m tomato.comparison --scenario rush --seed 42
uv run python -m tomato.comparison --scenario opposite --seed 105
uv run python -m tomato.comparison --scenario steady --seed 42
uv run python -m tomato.comparison --scenario rush --seed 0 --runs 30
uv run python -m tomato.comparison --scenario rush --seed 42 --large
```

The [replay](../tomato/comparison.py) generates locations, preparation times and arrivals once per seed. The policies each start with the same riders and a separate clock. **Standard** sends a single order per round trip using the normal radius. **Local pairing** checks the oldest waiting order against up to eight other ready orders and takes the feasible pair with the greatest distance saving. **Wider search** also opens the extended radius under current pressure, preserving one expected order and one spare slot in the simulated neighbouring area. Toggle **Allow wider search** to switch between the last two. Live dispatch does not hold an order to make a group or use the simulator's neighbour assumption.

### Mean of 30 runs per policy

Seeds 0–29, 48 orders each, 1,440 distinct generated orders replayed three times. Times are simulated minutes. Each column is an arithmetic mean of per-run metrics, including the per-run p95s.

| Metric | Standard | Local pairing | Pairing and wider search |
| --- | ---: | ---: | ---: |
| Mean READY to assignment | 28.97 | 21.74 | 17.99 |
| P95 READY to assignment | 60.07 | 51.55 | 44.70 |
| Mean READY to delivery | 38.60 | 31.52 | 28.82 |
| Round-trip km per order | 4.1004 | 3.6317 | 4.1291 |
| Orders per km | 0.2443 | 0.2762 | 0.2428 |
| Rider utilisation | 67.54% | 66.63% | 76.21% |
| Missed targets per 48 orders | 36.67 | 30.93 | 30.07 |
| Shared trips | 0 | 6.47 | 6.63 |
| Trips from the adjacent area | 0 | 0 | 4.07 |
| Runs with longer distance than standard | 0 | 0 | 19 |
| Duplicates / capacity violations | 0 / 0 | 0 / 0 | 0 / 0 |

The wider search cut mean wait by 37.9% against the individual-trip policy and increased distance by 0.7%. Extra approach and return travel can consume the savings from pairing. On opposite-demand seed 105, adding wider search to local pairing reduced mean wait from 4.42 to 2.56 minutes, increased distance from 2.985 to 3.590 km per order and increased missed targets from three to four. All 48 orders completed in each policy. This case shows why a shorter average wait is insufficient to choose a radius or staffing policy.

### Larger simulated case

One dinner rush, seed 42, 300 orders, 100 riders. Here riders finish their trips and return, so all 300 orders can be served. The HTTP saturation test below deliberately holds occupied slots.

| Policy | Mean wait | P95 wait | Mean delivery | Km/order | Missed targets | Shared trips |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Standard | 22.13 | 48.02 | 31.81 | 4.126 | 214 | 0 |
| Local pairing | 13.41 | 36.89 | 23.35 | 3.364 | 159 | 67 |
| Pairing and wider search | 8.95 | 28.83 | 20.49 | 4.156 | 147 | 68 |

**Model assumptions.** One kitchen, ceil(70% of riders) within 100–750 m, others at 3.3–4.9 km, drops at 0.75–2.9 km. A rush produces waves 105 seconds apart in three directions. Preparation takes 480–780 seconds against a ten-minute allowance. Both time budgets, delay and savings come from the [actual route evaluator](../tomato/routing.py). Travel time uses 22 km/h with a 1.25 path factor and one minute at each visit. Kilometres use spherical geometry. Delivery ends at the drop. Utilisation includes returning to base, divided by all rider time through the last return. The nearest-rank p95 uses the 95th percentile within a run. The CLI averages rounded per-run values. Duplicate and capacity counts check model invariants. The model has no live queue, offer expiry, GPS noise, traffic, customer cancellations or rider refusals.

## 2. How much could better pairing alone save?

```sh
uv run python -m scripts.route_lab --runs 30 --seed 42 --group-size 10
```

The [lab](../scripts/route_lab.py) generates 9,000 ready orders in 900 groups with a shared pickup and 1–5 km radial drops. It assumes riders at the pickup and excludes approach and return. Here the only question is which orders to group. The search over feasible disjoint pairs is exact within each small group. This is a separate model from the fleet replay.

| Selection | Mean delivery km per 300 orders | Change against separate trips |
| --- | ---: | ---: |
| Independent | 900.68 | 0% |
| Always take consecutive pairs | 964.80 | +7.12% |
| Check each consecutive pair | 859.23 | −4.60% |
| Greedy feasible pairs in tens | 691.55 | −23.22% |
| Exact matching in tens | 688.50 | −23.56% |

Blind pairing exceeded the delay limit in 3,798 of 4,500 attempts. The greedy pool accepted 2,965 pairs and its largest extra delay was 180 seconds. Exact search saved a further 3.05 km per 300 orders. The small gap gives little reason to hold live orders for a larger group.

## 3. Real local HTTP and database checks

Windows, Python 3.13.18, PostgreSQL 19.0, four dispatch worker threads and one local API process. Follow the [local setup](../README.md) and use an isolated database per test suite. Never point the destructive test fixtures at the hosted database. Set `ENABLE_EVAL=true` and the local test keys. For pytest only, set `ALLOW_DB_TESTS=1` on its own disposable database.

```sh
uv run python -m scripts.migrate
uv run python -m pytest -q
uv run python -m scripts.dev
```

In another terminal using the server's matching webhook configuration, run one exercise at a time. Each uses a fresh fleet.

```sh
uv run python -m scripts.simulate --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594 --orders 300 --riders 100 --seconds 120
uv run python -m scripts.capacity --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
uv run python -m scripts.bonus --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
uv run python -m scripts.walkthrough --url http://127.0.0.1:8000 --lat 12.971 --lng 77.594
```

Each saturation run submits 300 paid orders to one kitchen, with 100 moving riders and two slots per rider. All accepted orders stay open through validation. The expected ceiling is 200 assignments. The client computes inclusive p95 across GPS requests or accepted orders. The database intake interval spans first to last order creation.

| Local observation | Before time guards, f80352e | Initial timing trial | After lock fix, e65c000 | With comparison and advice |
| --- | ---: | ---: | ---: | ---: |
| Intake span, seconds | 119.585 | 119.591 | 119.593 | 119.590 |
| Through last READY response, seconds | 119.65 | 119.65 | 119.66 | 119.66 |
| GPS writes | 2,432 | 2,433 | 2,434 | 2,432 |
| GPS request p95, ms | 47 | 44 | 66 | 189 |
| READY request to acceptance p95, ms | 1,052 | 1,070 | 1,075 | 1,111 |
| Client retries | 0 | 2 | 0 | 0 |
| Distinct assigned / waiting | 200 / 100 | 200 / 100 | 200 / 100 | 200 / 100 |
| Maximum load | 2 | 2 | 2 | 2 |

The initial trial exposed two deadlocks when a worker tried to reference a partner that another transaction had locked. A nonblocking shared lock now lets the worker reserve an independent slot. The [regression](../tests/test_deadlines.py) retries route evaluation at acceptance. The last run used port 8138 and a fresh fleet in an existing local test database. SQL confirmed 200 assignment rows, 200 unique assigned orders, 200 assignment events, 100 active pair links and zero overloaded riders. Latency rose in that run. These are single observations on a shared development machine with uncontrolled background activity. They do not demonstrate higher throughput.

The [overload tests](../tests/test_bonus.py) used 24 concurrent quota attempts with a burst of five. Exactly five succeeded. A separate test held one real support request open with the optional concurrency cap set to one. Four more support calls and four reports received 503 with retry hints. Payment, acceptance, pickup and delivery completed while the first call was still blocked. Once released, support succeeded again. The [fault suite](../tests/test_delivery.py) separately covers duplicate, stale and lost queue deliveries, process death, early expiry and wakeups. Those failures are injected only in isolated tests.

### Rider selection after switching to a heap

A subsequent local run on the same workload used a min-heap for eligible riders and bounded selection for the three staffing candidates. The API reported 119.65 seconds through READY, 2,431 GPS writes, an 83 ms GPS p95, a 1,089 ms READY-to-accept p95 and zero retries. PostgreSQL measured 119.567 seconds from first to last creation, 200 distinct assignments, 200 assignment events, 100 active pair links, 100 remaining jobs and a maximum load of two. One timing observation cannot isolate the effect of the data structure.

For the [selection and matching tests](../tests/test_comparison.py), all 200 generated candidate sets returned exactly the same ordered IDs as full sorting. The exact pair optimiser agreed with independent enumeration of legal edge subsets on 100 graphs with up to ten vertices. An [integration test](../tests/test_bonus.py) locked the nearest tied rider, verified the other tied rider received the offer, then confirmed the unlocked rider received the next offer before a more distant one.

## 4. Hosted application checks

The [December 21 hosted run](TEST_RESULTS.md) used Vercel and Neon PostgreSQL 17. It recorded 300 orders, 200 unique assignments, 100 still searching, a maximum load of two and zero duplicates. The last READY response arrived at 120.66 seconds, 0.66 seconds beyond the pacing window. GPS p95 was 981 ms and READY to acceptance p95 was 2,356 ms.

On 23 December the same hosted exercise at `e65c000` recorded 2,460 GPS writes, GPS p95 of 1,006 ms and READY to acceptance p95 of 2,312 ms. The last READY response arrived at 120.79 seconds. Neon independently measured 119.604 seconds between the first and last creations. The cohort had 300 orders, 200 distinct assignments, 200 assignment events, 100 jobs left, 100 shared pairs and no rider above capacity two. The client recovered from 36 socket read timeouts. Vercel returned no runtime errors for that interval, which does not identify the cause. The client then gained a `retries_by_operation` field to separate failures by endpoint on future runs. The timed test intentionally leaves the cohort in place.

On 23 December at [e65c000](https://github.com/HimanshuMankotia/OpenTomato/commit/e65c000), the bonus exercise observed two waiting orders and no free local slots. An expanded offer reached a rider at 4,453 m. A later normal offer was at 111 m. The rider's estimated shared delivery distance was 889.56 m against 1,445.54 m separately, or 38.46% less for that one pair. The two customer views had different timing. The first delivery had no extra wait. The earlier-stop message disappeared when the first order closed. Both budget rejection cases completed as independent deliveries. The support burst returned 429 on request 17 with a retry hint and delivery succeeded. Refill means the exact request number varies.

The hosted walkthrough observed the first and replacement offers at 0.55 and 31.37 seconds, rejected the late acceptance and changed the live ETA from 270 to 98 seconds. The capacity test verified independent orders and slot reuse. A fresh two-customer browser trial encountered a network fetch error and passed on a new cohort with IPv4 preferred. Its cause is unconfirmed. Simulated browser locations do not test phone permission handling or physical GPS.

For browser checks, install dependencies in `tests/browser` as described in the README. Use new contexts and a development or authorised evaluation URL. The comparison exercise checks desktop and mobile widths, both settings, changed inputs and a repeated seed. The remaining exercises create real test orders.

```sh
node comparison.cjs http://127.0.0.1:8000
node pairing.cjs http://127.0.0.1:8000 12.971 77.594
node earlier.cjs http://127.0.0.1:8000 12.971 77.594
```

Only run hosted workloads on an approved evaluation deployment with the matching test configuration. These measurements cannot establish 50,000-order daily availability or hidden evaluator results.

## 5. Why 36 requests timed out

On 23 December the hosted run at [53e6d00](https://github.com/HimanshuMankotia/OpenTomato/commit/53e6d00) recovered from 36 socket read timeouts. They affected 21 offer polls, ten GPS updates, two creates, two status changes and one acceptance. Neon recorded an 8.641 s gap between creations. The first and last creations were 119.591 s apart, but the last READY event was at 120.461 s. The final client acknowledgement was at 120.770 s.

**Connection diagnosis.** A temporary instrumented repeat traced admission, connection reuse, header sends and response times. It observed two waves of exactly 36 stalled application requests. All 72 used existing sockets. The first wave sent at 28.134–31.242 s, the second at 90.807–92.192 s. Each occupied the entire pool until the eight-second read timeout released connections. Fresh, independent database health checks succeeded six times during each eight-second window. Fresh static requests also succeeded, while a separate reused static connection stalled. A 50 ms event-loop monitor saw no interval over 100 ms. Neon showed two corresponding gaps in order arrivals. This explains why failures arrived in groups of 36 across unrelated operations. The evidence does not identify which network hop lost progress. No server exception was reported for the original interval.

**Deadline diagnosis.** Uniform spacing starts the last order at 299 × 120 / 300 = 119.6 seconds. That leaves 400 ms for create, signed payment, restaurant acceptance and READY. Traced median send-to-response times were 274, 266, 274 and 312 ms respectively. In that repeat the final order actually started at 119.604 s and finished at 120.930 s. The two timeout bursts had already ended. The schedule alone can explain the overrun.

**Experiments.** All runs used one restaurant, 300 paid orders, 100 moving riders and two slots. These are sequential field observations with changing network conditions. The diagnostic run added independent health and static requests. Experimental transports were discarded after comparison.

| Trial | Final READY response | Transport outcome |
| --- | ---: | --- |
| Original uniform run | 120.770 s | 36 recovered socket read timeouts |
| Instrumented uniform repeat | 120.930 s | 72 socket read timeouts across two waves |
| Staggered rotation, uniform | 120.801 s | 34 socket read timeouts |
| Fresh connections, deadline pacing | 115.719 s | Four total timeouts and one read timeout, 6,562 fresh sends |
| Short HTTP/2 groups, deadline pacing | 118.484 s | 45 read timeouts, READY-to-accept p95 11,133 ms |
| Reserved connections, deadline pacing | 117.483 s | No timeouts, 54 delayed copies and no ordinary retries |
| Final repeat, same policy | 119.754 s | No timeouts, delayed copies or ordinary retries across 7,162 sends |

**What changed.** [transport.py](../scripts/transport.py) admits 27 primary requests and keeps nine additional connections available within the same limit of 36. One extra copy can race the original after four times the rolling p95 of up to 128 recent primary durations, clamped to 1–3 seconds. The transport waits for a usable result and cancels the remaining local wait. It preserves the eight-second socket read timeout. A slow original can still reach the server. This is why only known replay-safe requests qualify. Read conflicts on a duplicate payment or transition are reconciled against authenticated order state. The first corrected run issued 54 extra copies among 7,012 sends, about 0.77%. All 54 copies returned first. Their original waits were cancelled, so their eventual outcomes are unknown.

The [scheduler](../scripts/simulate.py) reserves the p95 of the most recent 64 complete order lifecycles plus the gap between p95 and median, with a floor of one original interval. It divides the remaining launch budget across the outstanding orders. Intervals stay between half the original spacing and the original spacing. A network stall cannot trigger an unbounded catch-up burst. For a fixed window the per-launch work is bounded. The deadline can still be missed if conditions deteriorate. No order launches before the timer starts. No acknowledgement is omitted.

**Final repeat.** The last order launched at 118.326 s. Its remaining work took 1.428 s through the last READY response. The API timelines showed a PLACED span of 118.324 s and 119.457 s from first PLACED to last READY. The largest gap was 0.786 s. All 300 orders had exactly one PLACED and one READY event, 200 unique assignments matched the rider acknowledgements and 100 remained searching. Maximum load was two. GPS p95 was 531 ms over 2,435 updates. Client READY-to-accept p95 was 2,621 ms. The first corrected run also passed all order checks, with a 2.422 s maximum placement gap, GPS p95 of 824 ms and READY-to-accept p95 of 2,699 ms. The last run did not experience a comparable socket failure wave.

**How to reproduce.** Use the 300-order simulator command in section 3 with an authorised evaluation URL. The default enables both changes. Add `--uniform` to preserve the old arrival times, `--no-hedge` to disable duplicate requests or both for a control. The client reports timing, request counts, extra attempts and per-operation failures. These changes are confined to the simulator. Meeting the client deadline partly reflects starting the final order earlier. It does not prove a faster production backend or eliminate the underlying network risk. The hosted tests use synthetic data and leave isolated test cohorts in place.

## 6. Backend query cost

On December 23 the [local profiler](../scripts/profile_backend.py) ran the same scenario on revision 0e88d4f and on the revised backend. Use a fresh, migrated local PostgreSQL database, evaluation mode and ALLOW_DB_TESTS=1. Run the scripts.profile_backend module once without an external worker. It creates a fleet of 100 riders with two slots each, signs payments for 220 orders, runs the real dispatch worker in process, accepts 200 offers and attempts 20 searches after capacity fills. All fixes must still be fresh for this short run.

| Operation | Samples | SQL calls per operation, before / after | Median ms, before / after |
| --- | ---: | ---: | ---: |
| GPS without repair | 100 | 3 / 1 | 13.76 / 11.54 |
| Empty poll | 100 | 2 / 1 | 11.23 / 9.52 |
| Poll with an offer | 200 | 2 / 1 | 11.85 / 10.25 |
| New order | 220 | 5 / 3 | 15.45 / 14.55 |
| Payment | 220 | 4 / 2 | 10.91 / 10.53 |
| Restaurant acceptance | 220 | 5 / 4 | 15.55 / 14.39 |
| READY | 220 | 6 / 5 | 16.37 / 15.55 |
| Successful dispatch, mean calls | 200 | 12 / 10 | 18.17 / 16.55 |
| First acceptance | 100 | 13 / 8 | 21.62 / 19.97 |
| Second acceptance | 100 | 15 / 9 | 23.71 / 22.35 |
| Search at capacity | 20 | 7 / 6 | 13.93 / 9.41 |

Total calls fell from 10,640 to 7,300 (31.4%). These counts cover application calls to Connection.execute in the measured operations. They exclude provisioning, transaction protocol, pool checks and internal database work. Times include local TestClient overhead on HTTP operations. One sequential run per version cannot establish hosted throughput. Some local tails rose, including payment p95 from 13.07 to 14.02 ms.

On PostgreSQL 19 with 100 fresh, fully occupied riders, EXPLAIN ANALYZE showed 100 probes of the attempts index for cooldowns before the change and one afterward. The candidate result went from 100 rows to zero in this case. The per-rider check for occupied slots remains. The [interview notes](interview/BACKEND.md) cover correctness under contention.

## 7. Uniform hosted backend comparison

**Did the backend improve?** Across two runs on [13c0887](https://github.com/HimanshuMankotia/OpenTomato/commit/13c0887), p95 time from READY to the first offer was 12.25% and 17.07% lower than the control. Assignment p95 fell 7.3% and 6.2%. GPS tails got worse. Both runs exceeded 120 seconds through the final READY response. These are three observations on a shared hosted service. They cannot predict the organizer's network or guarantee a speedup.

All three runs used [simulate.py](../scripts/simulate.py) and [transport.py](../scripts/transport.py) unchanged on December 23. The control options were `--uniform` and `--no-hedge`. Each run held 100 riders at two slots each, one kitchen, 300 orders over 120 seconds, five-second GPS, 36 shared connections and an eight-second socket read timeout. Each order went through create, signed payment, acceptance and READY. A local observer timed calls and compared first event timestamps in the authenticated order histories. The repeat also recorded when headers were sent. The observer sent no requests. Ordinary failure retries stayed enabled.

| Measurement | Before, 0e88d4f | After, 13c0887 | Repeat, 13c0887 |
| --- | ---: | ---: | ---: |
| Last launch (s) | 119.605 | 119.615 | 119.608 |
| Time from last launch to all READY responses (s) | 1.243 | 5.507 | 1.185 |
| Elapsed through last READY (s) | 120.848 | 125.122 | 120.793 |
| First to last PLACED (s) | 119.631 | 123.951 | 119.605 |
| First PLACED to last READY (s) | 120.508 | 124.805 | 120.504 |
| Longest gap between placements (s) | 0.853 | 2.819 | 8.14 |
| Order creation through READY p95 (ms) | 1494 | 1424 | 5777 |
| GPS p95 (ms) | 581 | 970 | 1019 |
| Client READY request to acceptance p95 (ms) | 2545 | 2382 | 2369 |
| Offer poll p95 (ms) | 392.34 | 325.59 | 352.57 |
| Rider acceptance request p95 (ms) | 371.71 | 320.78 | 344.65 |
| PLACED to READY p95 (ms) | 1123.9 | 1121.63 | 1426.11 |
| READY to first offer p95 (ms) | 145.47 | 127.65 | 120.64 |
| READY to assignment p95 (ms) | 2184.41 | 2024.81 | 2050.04 |
| First offer to assignment p95 (ms) | 1968.08 | 1913.64 | 1940.77 |
| Socket read timeouts | 1 | 0 | 36 |
| Ordinary retries | 1 | 0 | 36 |

All three cohorts had exactly one PLACED and one READY per order, 200 distinct assignments with matching events, 100 searching and no load above two. Waiting orders had no free slots because the exercise held accepted jobs open. Event intervals ending in an offer or assignment cover 200 orders. READY to assignment includes the rider polling interval. The first offer is measured at the worker's event write. GPS and the client acceptance series include queuing and retries. Individual request metrics cover successful calls.

**Where did the two minutes go?** The last launch was scheduled at 119.6 s, leaving 400 ms for four serial HTTP responses. The control's one timeout happened during validation after the timed phase. In the first run after deployment a late order creation took 5.055 s. The trace for that run cannot separate the wait for a connection from the response itself. In the repeat the stall had cleared before the last launch. The final order still needed 1.185 s. All elapsed times include the last acknowledgement.

**Why exactly 36 timeouts?** The repeat lost progress on all 36 reused connections. The failed attempts sent headers during a 1.465 s window with zero recorded queue wait. They covered 30 GPS writes, three creates, one payment and two status changes. Later operations waited up to 6.70 s to send. All three retried creates returned HTTP 201, so the earlier attempts had not already committed those orders. Ordinary retries recovered every operation.

Vercel request timestamps show a gap from 18:30:28.68 to 18:30:36.84 IST between order creations, consistent with the 8.14 s gap in PLACED events. From 18:30:30 to 18:30:35, all 57 logged requests were worker callbacks with HTTP 204 and none were public API calls. A separate queue callback returned HTTP 500 at 18:30:01 when another consumer already held the message. That occurred inside the queue client before dispatch logic ran. The data support a stall on the path from the client to logged API traffic. They do not pinpoint the failing network component. The database changes leave this risk unresolved.

## 8. TCP stalls and GPS latency

On December 23 the Windows client repeated the section 7 schedule against the public API. A local observer sampled only the simulator's own sockets, measured send and response times and recorded aggregate server timings. It sent no traffic. A separate Vercel build used the same simulator over HTTPS against the already live release. The build health check reported iad1 to iad1. Windows responses reported bom1 to iad1. The linked reports contain aggregate results only.

| Measurement | [Windows control](benchmarks/windows-d71a162.json) | [Windows optimized](benchmarks/windows-f433208.json) | [Vercel client](benchmarks/vercel-f433208.json) |
| --- | ---: | ---: | ---: |
| Backend revision | d71a162 | f433208 | f433208 |
| Last launch (s) | 119.608 | 119.608 | 119.602 |
| Final drain (s) | 4.332 | 1.376 | 0.427 |
| Elapsed through final READY response (s) | 123.941 | 120.984 | 120.029 |
| First to last PLACED (s) | 122.683 | 119.588 | 119.717 |
| First PLACED to last READY (s) | 123.589 | 120.699 | 119.993 |
| Longest gap between placements (s) | 8.615 | 8.340 | 0.506 |
| Create through READY p95 (ms) | 9493 | 4844 | 305 |
| GPS writes | 2498 | 2463 | 2443 |
| GPS p95 (ms) | 6582 | 1052 | 91 |
| READY request to rider acceptance p95 (ms) | 3746 | 2898 | 1309 |
| Socket timeouts and ordinary retries | 108 | 36 | 0 |

All three runs verified one PLACED and READY per order, 200 unique assignments, 100 searching, maximum load two and zero capacity violations. All three missed the client deadline. The first hosted-client result came from the [74a2ba0 build](https://github.com/HimanshuMankotia/OpenTomato/blob/74a2ba0/scripts/release_probe.py) against f433208. The build also verified that the fleet index was valid. Server event spans omit the beginning and end of the client interval.

**Why 36?** Four waves of 36 occupied every connection in the pool, three in the control and one after the change. For all 144 failed attempts the last sample showed 485 to 760 bytes still unacknowledged, a positive send window, one additional timeout episode and a retransmitted byte count that grew by five times the outstanding bytes. [Microsoft documents the TCP counters here](https://learn.microsoft.com/en-us/windows/win32/api/mstcpip/ns-mstcpip-tcp_info_v0). No observer interval exceeded 250 ms. On f433208 the 36 sends spanned 641 ms on reused connections. The eight-second read timeout forced 16 GPS writes, 16 polls, two creates, one payment and one status change to retry. Waiting requests could not get a socket. The earlier section 7 gap is consistent with this mechanism, although that run lacked TCP counters. The traces cannot identify the physical hop or distinguish lost request data from lost acknowledgements. The difference in wave count cannot be credited to the SQL changes.

**Why GPS p95 rose.** On f433208, 127 of 2,463 completed GPS fixes took over one second. Fifty came from the initial 100 simultaneous fixes. The other 77 fell in the stall and recovery window, 55.45 to 67.2 seconds on the observer clock. Including retries, moving fixes alone had a p95 of 432 ms. The 2,176 moving fixes outside recovery had a p95 of 310 ms. The reported 1,052 ms includes every fix. The earlier 970 ms run lacks the detailed trace required to split its costs.

Across successful final GPS attempts, p95 before send was 628 ms, p95 after send was 305 ms and p95 application time was 15.1 ms. Percentiles need not refer to the same fix. [app.py](../app.py) times application entry through response headers, excluding platform admission and network delivery. Failed attempts have no response timing.

**What the backend saved.** With 759 jobs belonging to other fleets, 24 local PostgreSQL 19 fixes without work for their own fleet went from a median 50 shared buffer hits to 15. The [fleet index](../migrations/003_fleet_due.sql) and waiting index let the database skip the slot and offer checks. This measures a 70% reduction in buffer hits for that case. Execution time also depends on planning, contention and transport.

**Why the Windows deadline was missed.** The stall had ended before the last launch. The final four requests took 566, 250, 265 and 293 ms, with 80.1 ms of combined application time. Roughly 1.30 s elapsed outside the measured handlers. Even the smallest observed non-handler times for each operation summed to 885 ms, compared with 400 ms available at the scheduled last launch. That comparison describes this route only.

## 9. Checkout through READY

On December 24, [profile_backend.py](../scripts/profile_backend.py) ran the same 220 orders before and after the [checkout change](https://github.com/HimanshuMankotia/OpenTomato/commit/656d2e1) on local PostgreSQL 19. The count includes the quota calls. It excludes protocol messages and statements internal to the database. Each duration includes TestClient overhead.

| Operation | SQL calls before / after | Median ms before / after | p95 ms before / after |
| --- | ---: | ---: | ---: |
| New order | 3 / 2 | 13.57 / 12.01 | 18.19 / 16.03 |
| Signed payment | 2 / 1 | 9.73 / 9.22 | 13.26 / 12.16 |
| ACCEPTED | 4 / 3 | 13.71 / 13.10 | 18.13 / 16.95 |
| READY | 5 / 3 | 14.21 / 13.49 | 18.96 / 17.24 |

The four operations required 3,080 calls before and 1,980 after, a 35.7% reduction. The local worker still used ten calls per successful dispatch and its median rose from 16.36 to 17.88 ms. This single sequential profile measures one workload. It does not isolate database contention or the time to publish to the hosted queue.

### Hosted client comparison

The same [one-time client](https://github.com/HimanshuMankotia/OpenTomato/blob/36f40f5/scripts/release_probe.py) ran from a Vercel build against the previous production release over the public HTTPS API. The [first build](https://vercel.com/plusminus1/opentomato/2ZWxQm9qY2ywGy6aJg7H4zaKaN6L) and [repeat build](https://vercel.com/plusminus1/opentomato/4yv2FEuwjqBYUSyXrMv1PjNv6hqa) require project access. The linked aggregate reports were transcribed from the build logs. Both use 300 orders over 120 seconds, one kitchen, 100 moving riders, uniform launches, no hedging, normal retries enabled and a health route of iad1 to iad1.

| Measurement | [Dec 23, f433208](benchmarks/vercel-f433208.json) | [Dec 24, 656d2e1](benchmarks/vercel-656d2e1.json) |
| --- | ---: | ---: |
| Last launch (s) | 119.602 | 119.601 |
| Final drain (s) | 0.427 | 0.177 |
| **Elapsed through last READY response (s)** | **120.029** | **119.778** |
| First to last PLACED (s) | 119.717 | 119.573 |
| First PLACED to last READY (s) | 119.993 | 119.689 |
| Longest gap between placements (s) | 0.506 | 0.525 |
| Create through READY p95 (ms) | 305 | 291 |
| GPS writes | 2443 | 2436 |
| GPS p95 (ms) | 91 | 102 |
| READY request to acceptance p95 (ms) | 1309 | 1305 |
| Socket timeouts / retries / hedges | 0 / 0 / 0 | 0 / 0 / 0 |

The repeat finished 222 ms inside the deadline. Both cohorts verified one PLACED and READY per order, 200 unique assignments, 100 still searching, maximum load two and zero capacity violations. The simulator holds all accepted orders open. The submission timer runs through the last READY response, with assignment and history validation afterwards.

GPS p95 increased 11 ms between these two builds. Neither had a timeout. The build logs lack per-fix timings, so the cause of this smaller change is unknown. A separate forecast change also landed between releases. One sample per revision cannot attribute the 250 ms change in final drain solely to the checkout optimization or guarantee the same result from another region.

### Windows repeat on the same release

The [December 24 Windows repeat](benchmarks/windows-839ed61.json) hit the public endpoint after the temporary build client was removed. Commit 839ed61 has an identical Git tree to 656d2e1. All successful responses used bom1 to iad1. The driver, 36 connections, eight-second read timeout, uniform spacing and disabled hedging were unchanged. The result was **120.711 s** through the final READY response. All 300 orders reached READY once, 200 held distinct assignments, 100 waited and no rider exceeded two.

| Measurement | f433208 | 839ed61 |
| --- | ---: | ---: |
| Client through READY (s) | 120.984 | 120.711 |
| First to last PLACED (s) | 119.588 | 119.590 |
| First PLACED to final READY (s) | 120.699 | 120.412 |
| Application create p95 (ms) | 20.73 | 13.41 |
| Application payment p95 (ms) | 16.51 | 7.42 |
| Application ACCEPTED p95 (ms) | 22.71 | 19.00 |
| Application READY p95 (ms) | 160.18 | 270.80 |
| Application GPS p95 (ms) | 15.1 | 15.2 |
| Client GPS p95 including retries (ms) | 1052 | 1482 |
| Client create through READY p95 (ms) | 4844 | 5425 |
| READY event to first offer p95 (ms) | 483.32 | 383.02 |
| READY event to assignment p95 (ms) | 2499.95 | 2128.64 |
| Client READY request to rider acceptance p95 (ms) | 2898 | 2495 |

The last launch at 119.603 s left about 397 ms. Its four requests took 260, 247, 298 and 301 ms. The application accounted for 87.2 ms in total. Roughly 1.02 s fell outside those handlers. The stall ended before that launch. READY handler p95 worsened despite a lower median of 47.85 ms versus 51.8 ms. All 20 successful READY calls above 160 ms preceded the stall. The aggregated handler timer cannot separate broker time from database and scheduling time.

**Why the Windows GPS tail grew again.** All 36 distinct reused sockets showed a new TCP timeout episode and retransmitted five times their outstanding byte count. The sends ran from 103.13 to 104.85 s on the observer clock. At this point the riders had filled their slots and finished polling. Thirty GPS calls, four creates, one payment and one READY timed out and retried. On f433208 the earlier stall hit 16 GPS calls and 16 polls.

| GPS fixes over one second | f433208 | 839ed61 |
| --- | ---: | ---: |
| Initial 100 fixes | 50 | 57 |
| Moving fixes that retried | 16 | 30 |
| Moving fixes without retry that waited over 500 ms to send | 61 | 70 |
| Other moving fixes | 0 | 0 |
| Total | 127 of 2463 | 157 of 2450 |

The repeat had 30 more slow fixes. All 100 slow moving fixes began during the incident window, defined from one second before the first affected send until two seconds after the last timeout. The other 2,125 moving fixes had a p95 of 325 ms. The overall p95 includes all 2,450 fixes. These results explain why the client tail worsened even with nearly identical GPS handler p95. They also show why the passing Vercel client result cannot be generalized to this route.

## 10. Where the TCP stall occurs

The [December 24 Windows run](benchmarks/windows-bb35992.json) exercised [bb35992](https://github.com/HimanshuMankotia/OpenTomato/commit/bb35992) against the public Vercel API. The original simulator and transport files were identical to the previous comparison. The observer sampled its sockets and took independent low-rate static HTTPS and Wi-Fi gateway measurements. Those control requests had their own connections and sent no credentials.

From 37.97 to 46.30 seconds on the observer clock, 18 reused connections to one IPv4 address each accumulated a new TCP timeout episode and retransmitted five times their unacknowledged bytes. Six reused connections to the other address reported a client socket error within 27 to 44 ms of send. The same two destination IPs completed **467** successful benchmark requests during that interval, 449 on reused connections and 18 on fresh ones. All eight Wi-Fi gateway samples replied. The four HTTPS controls also completed 18 requests. DNS provided those controls with two other IPv4 addresses.

At 56.17 seconds, both independent persistent HTTPS probes stalled within 8 ms of each other. Two fresh HTTPS probes and two Wi-Fi gateway probes completed during the same interval. Earlier failures hit sockets ranging from about 8 to 104 seconds old. The observations narrow the failures to established flows on the Windows-to-edge path. They rule out a simultaneous loss of the entire Wi-Fi link or of either benchmark destination in this run. They do not distinguish Windows filtering, router or carrier connection state, or Vercel edge flow state. The gateway's ICMP replies do not test its forwarding or translation of TCP traffic. Windows packet capture required privileges the session lacked, and no provider-side TCP capture was available. Traceroute probes stopped receiving replies before the public edge. A missing ICMP reply does not identify where HTTPS packets are lost. [Microsoft traceroute guidance](https://learn.microsoft.com/troubleshoot/windows-server/networking/trace-route-troubleshoot-tcp-ip-problems).

### Backend changes and the remaining deadline

[orders.py](../tomato/orders.py) checks order quota and creates the order in one SQL statement. The outcome gates the insert, so an exhausted quota creates no order or PLACED event. Successful requests through READY now use eight application SQL calls, down from nine. The READY handler sends the SQL that writes state, timeline and the dispatch job while waiting for the queue publication. It holds the order lock until both finish. A 15-trial local test with a 40 ms database delay and a 40 ms stand-in for broker wait measured median 86.87 ms in series and 53.33 ms overlapping. That test measures the overlap under those delays.

| Windows metric | 839ed61 | bb35992 |
| --- | ---: | ---: |
| First to last PLACED (s) | 119.590 | 119.597 |
| First PLACED to final READY (s) | 120.412 | 120.371 |
| Elapsed through final READY response (s) | 120.711 | 120.768 |
| Longest placement gap (s) | 8.365 | 1.064 |
| Checkout p95 from client (ms) | 5425 | 1626 |
| Create p95 in application (ms) | 13.41 | 10.30 |
| READY p95 in application (ms) | 270.80 | 270.70 |
| GPS p95 from client (ms) | 1482 | 624 |
| GPS p95 in application (ms) | 15.2 | 16.1 |
| Ordinary retries | 36 | 24 |

All 300 orders reached READY once. Both runs produced 200 unique assignments and 100 waiting orders with zero capacity violations. One Windows comparison cannot assign the reduction in socket failures or client checkout p95 to the SQL change.

The final order launched at 119.611 s, after TCP recovery. The four sequential calls took 1.157 s. The application accounted for 178.5 ms, leaving about 978 ms outside the measured handlers. The minimum observed time outside the handlers for each of the four operations summed to 880 ms, compared with 389 ms available after launch. Even removing every measured handler millisecond from that last order would leave the Windows result over budget. A shorter client-to-backend path is required to meet this schedule under the observed conditions.

The separate [same-region build log](https://vercel.com/plusminus1/opentomato/EryXe4piJx629Mn1NKL99gtDStXx) for 794bd07 recorded **119.760 s** against bb35992 in iad1. The [aggregate report](benchmarks/vercel-bb35992.json) contains the original uniform workload, 300 orders, 100 riders, zero hedges, zero ordinary retries and zero socket timeouts. The last launch was 119.601 s. Checkout p95 fell from 291 to 271 ms and GPS p95 from 102 to 87 ms versus the preceding same-region run. All 300 reached READY, 200 uniquely assigned and 100 waiting. The 18 ms improvement in one pair of runs does not isolate the effect of publication overlap from variation in the hosted path.
