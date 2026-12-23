# Dispatch research and implementation decisions

Reviewed 23 December 2026. [Run the experiment](https://opentomato.vercel.app/compare.html) · [Measurements](BENCHMARKS.md) · [Live decision flow](BONUS.md)

## Audit before the second release

At [f80352e](https://github.com/HimanshuMankotia/OpenTomato/tree/f80352e), the worker already had independent slots, distance checks, retryable offers and a pressure calculation. The audit separated live constraints from questions we can answer offline.

| Area | Starting point | Decision and way to check it |
| --- | --- | --- |
| Mandatory dispatch | Implemented | Keep paid READY events, durable asynchronous jobs, nearest eligible fresh fixes, slot constraints, 30-second expiry, 60-second offline cutoff, signatures, order keys, all endpoints and the five support tools. [Lifecycle tests](../tests/test_delivery.py) |
| Pairing | Partial | Both delivery orders and optional nearby pickups were supported. Add individual time budgets, guard against a locked partner and keep independent assignments when planning fails. [Deadlines](../tests/test_deadlines.py) |
| Tracking and help | Partial | Reconnection, phase timing and stop numbers existed. Use a confirmed active plan to report an earlier stop and only the current customer's timing. Remove the indication after a partner closes. [Browser exercise](../tests/browser/earlier.cjs) |
| Pressure | Partial | Indexed local demand, free slots, cooldown, dynamic radius, oldest waiting wakeups and a five-minute forecast existed. Add read-only [staffing advice](../tomato/coverage.py) with a protected reserve and forecast error margin. |
| API protection | Implemented, with limited concurrency evidence | Keep per-operation atomic token budgets. Gate optional reports before taking a database connection. Hold one support call open, saturate optional capacity and verify the order lifecycle. [Integration tests](../tests/test_bonus.py) |
| Measurable comparison | Missing beyond a small route experiment | Replay the same generated arrivals under three policies. Show unfavourable changes, individual decision traces and missed targets. Compare exact versus greedy pair selection offline. [Methods and limits](BENCHMARKS.md) |
| Citywide matching, dynamic prices, paid routing and model training | Unnecessary for the brief | Sparse evaluation histories cannot establish road speeds or train a reliable demand model. Global assignment could violate nearest-rider selection. Preserve the existing free deployment. |

## Company evidence

These results come from the companies' own reports. They measure different outcomes and do not establish a change in market share. OpenTomato uses simpler policies that can run on its existing free infrastructure.

| Company | What happened in the published system | What we use |
| --- | --- | --- |
| Swiggy | Its [FY 2025–26 report, p. 12](https://www.swiggy.com/corporate/wp-content/uploads/2026/12/Swiggy_Sustainability_Report.pdf#page=12) attributes 8.9 million avoided kilometres to Eco Saver. A separate [Instamart engineering account](https://medium.com/swiggy-bytes/assignment-routing-optimization-for-swiggy-instamart-delivery-part-i-2e8fb3115463) describes time-window and greedy batching. | Require a distance benefit and protect each delivery time. Two slots make exhaustive route comparison inexpensive. |
| Amazon | [CONDOR](https://www.amazon.science/latest-news/the-science-behind-grouping-amazon-package-deliveries) reconsidered delivery grouping before departure. One experiment required about 0.5% fewer routing resources. | Make an immediate offer, then re-evaluate the route with current location and custody as the second order is accepted. |
| Rapido | [A Hyderabad experiment](https://medium.com/rapido-labs/improving-dispatch-with-data-6a307dab7ecc) used historical travel times by area and time. Median pickup ETA was about 9% lower and mean ETA almost 13% lower in the test group. A roughly 3% difference existed beforehand. | Keep nearest eligible rider ordering as required. Use spatially indexed live fixes, an exact distance check and smoothed speed for ETA. Real road travel times would require data we do not collect. |
| Zomato | [Kitchen-ready signals](https://medium.com/zomato-technology/the-deep-tech-behind-estimating-food-preparation-time-e5068807acb0) separated food readiness from rider arrival. Initial results showed a 9% improvement in predictions within five minutes. | Measure acceptance to READY separately from assignment, pickup and delivery. Dispatch starts at READY. We do not infer restaurant training labels from rider pickup. |
| Uber | [Marketplace balancing](https://www.uber.com/us/en/blog/reinforcement-learning-for-modeling-marketplace-balance/) used expected future driver availability. Switchback experiments reported 2.2% fewer rider cancellations. [Cinnamon](https://www.uber.com/jm/en/blog/from-static-rate-limiting-to-intelligent-load-management/) used overload signals and priority shedding. One database overload test measured 5,400 versus 3,000 queries/s. | Observe local slot pressure, expand a bounded search, keep forecasts advisory and cap optional concurrent work. This is a deterministic policy without reinforcement learning or global adaptive shedding. |
| AWS | [Full jitter](https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/) more than halved calls in a simulation with 100 contending clients. | Spread simulator retries, retain original payment bytes and order keys, and use server retry hints for throttled requests. |

## Evidence from other systems

| Source and evidence type | Mechanism or result | Relevance and limit |
| --- | --- | --- |
| [DoorDash dispatch engineering](https://careersatdoordash.com/blog/using-ml-and-optimization-to-solve-doordashs-dispatch-problem/) | Scores offers and considers groups of deliveries, available supply and when to dispatch. | Check each customer's projected delivery as well as distance. Offer immediately, then reconsider if another paid order becomes ready before pickup. Deliberate waiting for an unready order is excluded. |
| [Stripe rate limiter design](https://stripe.com/blog/rate-limiters) | Separates request frequency, concurrent expensive work and priority under overload. | PostgreSQL stores shared time-based token balances. A per-process semaphore limits support, reports and comparisons. Quota exhaustion gives 429, local saturation gives 503. Neither mechanism guarantees uptime if PostgreSQL itself is unavailable. |
| [Mint reporting on Zepto and Flipkart Minutes](https://www.livemint.com/companies/quick-commerce-firms-algorithms-group-orders-cut-costs-swiggy-zomato-bigbasket-blinkit-delivery-workers-11762933728601.html) | Zepto described grouping nearby drops to reduce return journeys. Flipkart described automatic grouping when demand at a store rises. | Count the return journey in the fleet experiment. Recalculate local pressure for each search. Never relax time limits during a spike. The statements do not reveal a scoring formula or a controlled percentage gain. |
| [HDFC Securities analyst report, p. 25](https://www.hdfcsec.com/hsl.docs/Zomato%20-%20IC%20-HSIE-202502041540337914675.pdf?t=040220251619481948#page=25) | Compares order density as an efficiency indicator. | Measure waiting orders and free slots within the pickup area. The report does not establish that changing one dispatch rule caused market performance. |
| [Restaurant meal delivery problem, Transportation Science](https://ideas.repec.org/a/inm/ortrsc/v55y2021i1p75-100.html) | Studies uncertain ready times, deadlines and bundling under changing demand. | Use actual READY timestamps and test a late second pickup. Our deterministic ETA lacks a distribution for restaurant delays. |

## What FoodMatch changes about the experiment

[FoodMatch, section V-D](https://arxiv.org/pdf/2008.12905#page=10) evaluates grouping and vehicle matching on Swiggy data with changing road travel times. It builds compatible groups, limits candidate search and uses minimum-weight matching to consider several assignments together. The authors report about 30% lower average **extra delivery time** and 20% more **orders per kilometre** than their greedy comparison. Extra delivery time is a different quantity from time waiting for a rider. Their figures cannot be transferred to this simulator.

In the [route lab](../scripts/route_lab.py) an edge represents two feasible orders. Its weight is the distance saved relative to two direct trips. Greedy selection can pick a 10 m benefit that blocks two disjoint 6 m benefits. The exact search considers leaving each order alone and pairing it with each feasible remaining order. It represents remaining orders as a bitmask, caches solutions for each subset and caps groups at ten. This answers a narrow question about pairing at one restaurant. It omits citywide vehicle matching, future positions and road travel times. It has no path to live offers.

The [fleet replay](../tomato/comparison.py) adds waiting, trip duration, location, rider release and deadlines. It compares a simple individual-trip benchmark with batching alone and batching with wider search. The same initial riders and orders let us see how reducing wait can increase travel. The live worker still checks the nearest eligible rider first and pairs only orders that rider can already carry.

## Failures worth reproducing

Public discussions are individual accounts. They help select adversarial cases and cannot estimate how often a platform fails.

| Report | Testable failure | Safeguard |
| --- | --- | --- |
| [Swiggy customer discussion](https://www.reddit.com/r/swiggy/comments/1pp6ip7/how_tf_do_they_batch_orders/) | Deliveries in opposite directions make a group inefficient. | Repeat with reversed input order. A route needs positive savings above the configured threshold and bounded delay. [Geometry tests](../tests/test_routing.py) |
| [Delivery partner discussion](https://www.reddit.com/r/doordash_drivers/comments/1l2fk3y) | Food already collected waits for the second restaurant. | Require two paid READY orders. Recheck custody, ages and both deadlines at acceptance. A second failed offer cannot undo the first assignment. |
| [Hacker News discussion of grouped pickups](https://news.ycombinator.com/item?id=38522031) | A customer cannot tell why a courier is visiting another stop. | Show an earlier delivery only while an accepted shared route proves it. Omit the partner's identity, address and order ID from the customer's explanation. |

## Implementation boundaries

- Direction is tested by comparing actual sequences of spherical legs. A common compass bearing alone cannot prove that a route is shorter.
- Default budgets apply because the order contract supplies no food category. These are configurable service targets. They do not certify food safety or promise an arrival time. A single order that is already late still needs service.
- Payment, readiness, capacity and timing are hard eligibility checks. Among permitted routes we minimise total travel, then delay, with stable tie breaking. We found no validation for an arbitrary weighted score that could trade a deadline for distance.
- Repositioning suggestions require fresh idle supply and enough forecast history at the proposed origin. A suggestion moves nobody. The live search can still use the nearest eligible rider in its allowed radius. An advisory reserve cannot guarantee neighbouring service levels.
- The [release guide](BONUS.md) covers migration, verification, flags and rollback. Revisit defaults only after collecting representative travel, preparation, cancellation and late-delivery measurements.
