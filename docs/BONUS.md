# How OpenTomato decides whether to share a route

Open **Dispatch** for an order to see what the worker observed. A rider can carry two unrelated orders. The app shows stop numbers only after both orders have been accepted and the combined route passes the checks below.

## Evidence and design choices

These results come from the companies' own reports. They measure different outcomes and do not establish a change in market share. OpenTomato uses simpler policies that can run on its existing free infrastructure.

| Company | What happened in the published system | What we use |
| --- | --- | --- |
| Swiggy | Its [FY 2025–26 report, p. 12](https://www.swiggy.com/corporate/wp-content/uploads/2026/12/Swiggy_Sustainability_Report.pdf#page=12) attributes 8.9 million avoided kilometres to Eco Saver. A separate [Instamart engineering account](https://medium.com/swiggy-bytes/assignment-routing-optimization-for-swiggy-instamart-delivery-part-i-2e8fb3115463) describes time-window and greedy batching. | Require a distance benefit and protect each delivery time. Two slots make exhaustive route comparison inexpensive. |
| Amazon | [CONDOR](https://www.amazon.science/latest-news/the-science-behind-grouping-amazon-package-deliveries) reconsidered delivery grouping before departure. One experiment required about 0.5% fewer routing resources. | Make an immediate offer, then re-evaluate the route with current location and custody as the second order is accepted. |
| Rapido | [A Hyderabad experiment](https://medium.com/rapido-labs/improving-dispatch-with-data-6a307dab7ecc) used historical travel times by area and time. Median pickup ETA was about 9% lower and mean ETA almost 13% lower in the test group. A roughly 3% difference existed beforehand. | Keep nearest eligible rider ordering as required. Use spatially indexed live fixes, an exact distance check and smoothed speed for ETA. Real road travel times would require data we do not collect. |
| Zomato | [Kitchen-ready signals](https://medium.com/zomato-technology/the-deep-tech-behind-estimating-food-preparation-time-e5068807acb0) separated food readiness from rider arrival. Initial results showed a 9% improvement in predictions within five minutes. | Measure acceptance to READY separately from assignment, pickup and delivery. Dispatch starts at READY. We do not infer restaurant training labels from rider pickup. |
| Uber | [Marketplace balancing](https://www.uber.com/us/en/blog/reinforcement-learning-for-modeling-marketplace-balance/) used expected future driver availability. Switchback experiments reported 2.2% fewer rider cancellations. [Cinnamon](https://www.uber.com/jm/en/blog/from-static-rate-limiting-to-intelligent-load-management/) used overload signals and priority shedding. One database overload test measured 5,400 versus 3,000 queries/s. | Observe local slot pressure, expand a bounded search, keep forecasts advisory and cap optional concurrent work. This is a deterministic policy without reinforcement learning or global adaptive shedding. |
| AWS | [Full jitter](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/) more than halved calls in a simulation with 100 contending clients. | Spread simulator retries, retain original payment bytes and order keys, and use server retry hints for throttled requests. |

## From READY to a confirmed route

```mermaid
flowchart TD
    A[Paid order becomes READY] --> B[Order and job in one transaction]
    B --> C[Queue worker locks order and job]
    C --> D[Measure waiting orders and free slots nearby]
    D --> E[Find nearest fresh eligible rider inside allowed radius]
    E -->|No slot| F[Retry on deadline or capacity change]
    F --> C
    E -->|Slot available| G[Lock rider and reserve one slot for 30 seconds]
    G -->|Timeout| C
    G -->|Accept| H[Recheck expiry, GPS, partner and route]
    H --> I[Commit one assignment and any confirmed route]
    I --> J[Order snapshots, SSE, support and Dispatch]
```

**Matching.** The worker uses PostgreSQL's GiST bounding box followed by spherical distance. It skips stale fixes, full riders, recent expired attempts on this order and locked candidates. A partial unique index on active offers protects each slot. Another protects each order. The assignment primary key prevents a second accepted rider. An incompatible pair can still use separate slots. There is no intentional wait for extra candidates.

### Protecting each customer's time

At proposal and confirmation, subtract each meal's age since READY from its freshness budget. Separately subtract elapsed time since PLACED from that order's preparation allowance plus its delivery allowance. Round the remaining budgets down to whole seconds and the projected arrival up. The route must leave the configured reserve in **both** budgets for **both** customers. Evaluate both drop sequences before rejecting the pair. Repeated offers never reset either clock.

For example, food ready for 24 minutes has six minutes left under the default 30-minute freshness target. A 5-minute projection leaves exactly the one-minute reserve. A 6-minute projection rules out that route, even with large distance savings. An earlier promise can rule it out sooner. These are adjustable product simulations. There is no inference about temperature, ingredients or food safety.

The [pure evaluator](../tomato/routing.py) accepts optional `ready_age_seconds`, `placed_age_seconds` and `prep_minutes` for synthetic orders. A simulator may override `freshness_seconds` from READY and `promise_seconds` from PLACED. Omitted synthetic ages represent newly ready orders. Live decisions read both event timestamps and decline to batch when either timestamp is missing. The production order API accepts no timing overrides.

The second customer's tracking view and support response explain the earlier stop only while both assignments are confirmed. They compare the customer's remaining ETA with a solo trip using the same location and speed. The difference changes with movement. The rider can inspect distance savings on the Rider screen while the trip is shared. The customer never receives the other order's itinerary or deadline.

**Timing.** The [planner](../tomato/routing.py) compares two drop sequences at a shared pickup. With `ENABLE_MULTI_PICKUP=true`, it checks four overlapping pickup and drop sequences for two restaurants within `MAX_PICKUP_GAP_METERS` (1,000 by default). Two more legal sequences finish one order before collecting the other and count as independent trips. The evaluation hook gives every restaurant the same test centre, so multi-restaurant planning defaults off. Unit tests use distinct pickups.

For each route, sum the great-circle legs from the first pickup to the final drop. Compare with the sum of the two direct restaurant-to-customer distances. This excludes the approach on both sides. For delay, start both direct estimates and the shared trip at the same rider fix. Multiply each travel distance by 1.25, divide by speed in metres per second and add a minute per visit. Use the larger of the two ETA increases. Reject zero baseline, less than 10% savings or more than 180 seconds of added time by default. Among passing routes choose shortest total travel including approach, then least delay, then stable IDs. The defaults in [.env.example](../.env.example) are project choices. They bound estimated delay at acceptance, without promising actual arrival times.

**Concurrency.** Acceptance locks its order, offer and rider. It reads the other accepted order with a nonblocking shared lock. If another transaction holds that row for pickup or cancellation, both jobs stay independent. The final write checks the database clock and fresh GPS again. A timeout cannot change the first assignment. Tracking uses only two active accepted offers and the stored confirmed stop order. It removes completed legs, drops the link when a partner closes and never returns the paired customer's coordinates or ID in the explanation. Stop order is guidance. Independent ETAs omit time spent on unrelated work.

## Surge and overload

The [pressure calculation](../tomato/pressure.py) uses a circle per pickup in the same fleet. Count waiting READY orders without a live offer. Count unreserved slots on fresh riders, excluding candidates in cooldown. A shortage with zero slots is critical and the ratio is null. Otherwise demand above supply is busy and at least twice supply is surge. When demand exceeds supply and reaches `SURGE_MIN_ORDERS` (default two), the radius expands from 3 to 6 km. A single waiting order with no local rider still uses the normal radius. No prices change. A slot release or fresh GPS can wake parked work. At the next search, recalculate from scratch.

A separate forecast counts READY events in up to six completed five-minute intervals. After at least three intervals from the first observed event, each update gives 40% weight to the newest count and 60% to the prior estimate. Empty intervals contribute zero. The last absolute error compares the prior prediction with the newest count. Sparse history returns null. Neither prediction nor error can override live eligibility, reserve a rider or change the radius. We have no validated evidence for repositioning riders between zones.

The [rate limiter](../tomato/limits.py) uses one PostgreSQL row per caller and operation across app instances. It stores the time at which a continuously refilling token bucket would become full. An atomic upsert advances this time by one token interval if the burst budget permits. Rejections leave the time unchanged and return HTTP 429 with rounded-up `Retry-After` seconds. A short separate transaction keeps slow work out of the limiter lock. Support allows 15 requests per minute with burst 15. GPS allows 120 per minute with burst 30. The standard five-second ping needs 12 per minute. Other budgets accommodate a single restaurant handling the evaluation cohort. Support and admin reports together can occupy at most half the configured pool per process (minimum one). When saturated they return 503 with a retry hint. Payment, acceptance and delivery do not acquire that semaphore. The concurrency limit is local. The quotas are shared. A distributed flood still needs upstream protection. Old bucket rows need periodic retention management for continuous use.

## Reproduce and release

1. Apply [migration 002](../migrations/002_bonus.sql) with `uv run python -m scripts.migrate` before deploying the code. It adds two nullable JSON columns, a partial index and a token table. Test against an isolated database. The previous deployment can continue to use the original tables.
2. Run `uv run python -m scripts.route_lab --runs 30 --seed 42` for a repeatable offline comparison. The pooled algorithm is a greedy comparison with ten simultaneously available orders. Live dispatch does not delay an order to build this pool.
3. Run [the bonus exercise](../scripts/bonus.py) as shown in the README. It generates demand and GPS through normal APIs. The worker must expand its search, confirm a route, throttle support and still allow delivery. Use [the capacity exercise](../scripts/capacity.py) for incompatible jobs. Use the isolated tests for concurrent acceptances, a partner cancelled mid-route and GPS floods.
4. On the live site use the same pickup on a second delivery, choose nearby drops in one direction, and accept both before pickup. Inspect **Dispatch** or authenticated `GET /api/orders/{id}/dispatch`. Search counts are recorded at the worker decision. Estimates appear only while the pair is active. Kitchen, assignment, pickup and delivery durations come from actual events. Refresh the view to inspect a new search during an extended wait.
5. After CI and deployment, compare the live revision to GitHub, check anonymous access, perform an authenticated walkthrough and inspect errors. Disable new pairing via `ENABLE_BATCHING=false` or radius expansion via `ENABLE_SURGE=false` on redeploy. To roll back the entire release, restore the previous application revision and leave the additive schema in place. Old code does not interpret new decision metadata. Keep multi-pickup disabled during a mixed-version rollout.

[Measured results and limitations](TEST_RESULTS.md) · [Architecture](../ARCHITECTURE.md)
