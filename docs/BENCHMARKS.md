# Reproduce the dispatch measurements

23 December 2026 · [Run a comparison](https://opentomato.vercel.app/compare.html) · [Full test record](TEST_RESULTS.md) · [Policy and rollout](BONUS.md)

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

The wider search cut mean wait by 37.9% against the individual-trip policy but increased distance by 0.7%. Pairing can save delivery legs while the extra approach and return from another area consume those savings. The high missed-target count shows that batching cannot solve sustained undersupply. It can reject an unsafe pair and still have to dispatch a late solo order.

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
