# How OpenTomato decides whether to share a route

Open **Dispatch** for an order to see what the worker observed. A rider can carry two unrelated orders. The app shows stop numbers only after both orders have been accepted and the combined route passes the checks below.

[Company results, independent research and failure cases](RESEARCH.md) · [Measurements and reproducible comparisons](BENCHMARKS.md)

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

**Matching.** The worker uses PostgreSQL's GiST bounding box followed by spherical distance. It skips stale fixes, full riders, recent expired attempts on this order and locked candidates. After the pressure decision, the worker heapifies eligible riders by distance and ID. It tries the minimum first and pops another only if reservation fails. A partial unique index on active offers protects each slot. Another protects each order. The assignment primary key prevents a second accepted rider. An incompatible pair can still use separate slots. There is no intentional wait for extra candidates.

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

A separate forecast counts READY events in up to six completed five-minute intervals. It requires arrivals in at least two intervals spanning at least three completed intervals. Each update gives 40% weight to the newest count and 60% to the prior estimate. Empty intervals contribute zero once there is enough history. The last absolute error compares the prior prediction with the newest count. Sparse history returns null. Neither prediction nor error can override live eligibility, reserve a rider or change the radius. An administrator can inspect a read-only suggestion through `GET /api/ops/coverage/{id}`. It compares the current queue plus the rounded-up forecast with local free slots. It checks at most three nearby idle riders, excludes overlapping supply and requires a donor forecast. After lending, the origin must retain enough slots for waiting orders, rounded-up expected arrivals, the last absolute forecast error rounded up and one more spare slot. An actual move still needs human judgment. The system does not relocate riders or reserve slots on the basis of a forecast.

The [rate limiter](../tomato/limits.py) uses one PostgreSQL row per caller and operation across app instances. It stores the time at which a continuously refilling token bucket would become full. An atomic upsert advances this time by one token interval if the burst budget permits. Rejections leave the time unchanged and return HTTP 429 with rounded-up `Retry-After` seconds. GPS and ordinary offer polling gate the operation with the same quota statement. GPS keeps the quota lock through any necessary queue repair. Other endpoints charge the quota separately before longer operations. Support allows 15 requests per minute with burst 15. GPS allows 120 per minute with burst 30. The standard five-second ping needs 12 per minute. Other budgets accommodate a single restaurant handling the evaluation cohort. Support, comparisons and admin reports together can occupy at most half the configured pool per process (minimum one). When saturated they return 503 with a retry hint. Payment, acceptance and delivery do not acquire that semaphore. The concurrency limit is local. The quotas are shared. A distributed flood still needs upstream protection. Old bucket rows need periodic retention management for continuous use.

## Reproduce and release

1. Apply [migration 002](../migrations/002_bonus.sql) with `uv run python -m scripts.migrate` before deploying the code. It adds two nullable JSON columns, a partial index and a token table. Test against an isolated database. The previous deployment can continue to use the original tables.
2. Run `uv run python -m scripts.route_lab --runs 30 --seed 42` for a repeatable offline comparison. The pooled algorithm is a greedy comparison with ten simultaneously available orders. Live dispatch does not delay an order to build this pool.
3. Run [the bonus exercise](../scripts/bonus.py) as shown in the README. It generates demand and GPS through normal APIs. The worker must expand its search, confirm a route, throttle support and still allow delivery. Use [the capacity exercise](../scripts/capacity.py) for incompatible jobs. Use the isolated tests for concurrent acceptances, a partner cancelled mid-route and GPS floods.
4. On the live site use the same pickup on a second delivery, choose nearby drops in one direction, and accept both before pickup. Inspect **Dispatch** or authenticated `GET /api/orders/{id}/dispatch`. Search counts are recorded at the worker decision. Estimates appear only while the pair is active. Kitchen, assignment, pickup and delivery durations come from actual events. Refresh the view to inspect a new search during an extended wait.
5. After CI and deployment, compare the live revision to GitHub, check anonymous access, perform an authenticated walkthrough and inspect errors. Disable new pairing via `ENABLE_BATCHING=false` or radius expansion via `ENABLE_SURGE=false` on redeploy. To roll back the entire release, restore the previous application revision and leave the additive schema in place. Old code does not interpret new decision metadata. Keep multi-pickup disabled during a mixed-version rollout.

[Measured results and limitations](TEST_RESULTS.md) · [Architecture](../ARCHITECTURE.md)
