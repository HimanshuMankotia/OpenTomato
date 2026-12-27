# OpenTomato architecture

The dispatch worker decides which rider gets an offer. The order API alone can confirm a rider's acceptance. PostgreSQL enforces the shared invariants across both processes.

```mermaid
flowchart LR
    C[Customer] -->|JWT and checkout key| A[FastAPI orders]
    K[Restaurant] -->|Accept / Ready| A
    P[Mock provider] -->|Signed raw body| W[Payments]
    R[Rider phone] -->|GPS every 5 s| L[Location ingestion]
    R -->|Poll and accept| A
    A -->|Order, event, dispatch job| DB[(PostgreSQL)]
    W -->|Deduplicated payment| DB
    L -->|Latest position and speed| DB
    A -->|Wakeup only| Q[Vercel Queues]
    L -->|Wake eligible backlog| Q
    Q --> D[Private dispatch consumer]
    D -->|Reserve or expire a slot| DB
    D -->|Delayed deadline or retry| Q
    DB --> S[Authorized SSE snapshots]
    S -->|Status, location, ETA| C
    C --> H[Support intent classifier]
    H --> T[Read-only order tools]
    DB --> T
    T -->|Verified reply| C
```

## Dispatch sequence

```mermaid
sequenceDiagram
    participant K as Restaurant
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Q as Vercel Queues
    participant W as Worker
    participant R as Rider
    K->>API: Mark paid ACCEPTED order READY
    API->>DB: Charge restaurant status quota
    API->>DB: Guard on owner, payment and ACCEPTED, then write READY, event and job
    DB-->>API: Return order and due time while holding the row lock
    API->>Q: Publish order ID and database deadline
    Q-->>API: Message accepted
    API->>DB: Commit all three writes
    API-->>K: READY response
    Q->>W: Deliver at least once
    W->>DB: Lock order, check due job, rank nearby riders
    alt Free slot
        W->>DB: Lock rider and recheck slots
        W->>DB: Read both PLACED and READY clocks if sharing is possible
        W->>DB: Reserve slot and record offer
        W->>Q: Schedule check tagged with offer expiry
        W->>DB: Commit reservation
        R->>API: Poll active offers
        alt Acceptance before deadline
            R->>API: Accept offer
            API->>DB: Lock order, offer and rider
            API->>DB: Recheck live fix, custody and both time budgets
            API->>DB: Check DB clock, assign, remove job
            API-->>R: Assignment confirmed
            Q->>W: Deadline callback finds no job
        else Deadline passed
            opt Early delivery for this expiry
                Q->>W: Deadline callback
                W-->>Q: Retry after remaining database time
            end
            Q->>W: Due callback or recovered wakeup
            W->>DB: Expire, release slot, search next candidate
            R->>API: Late acceptance
            API-->>R: 409 OFFER_EXPIRED
        end
    else No eligible candidate
        W->>DB: Keep job waiting
        W->>Q: Backoff or wait for capacity wakeup
    end
```

FastAPI provides schema validation, OpenAPI and HTTP streaming in one runtime. PostgreSQL handles both spatial filtering and serialized writes, avoiding a second source of truth for availability. Vercel Queues supplies independent hosted execution and delayed retries, while PostgreSQL retains business deadlines. Leaflet displays browser-confirmed positions on OpenStreetMap. The local support classifier needs no external credentials.

## Data model

```mermaid
erDiagram
    ACTORS ||--o| KITCHENS : operates
    ACTORS ||--o| LOCATIONS : pings
    ACTORS ||--o{ SLOTS : capacity
    ACTORS ||--o{ ORDERS : owns
    ORDERS ||--o{ PAYMENTS : receives
    ORDERS ||--o| DISPATCH_JOBS : queues
    ORDERS ||--o{ EVENTS : records
    ORDERS ||--o{ OFFERS : attempts
    SLOTS ||--o{ OFFERS : reserves
    ORDERS ||--o| ASSIGNMENTS : confirms
    OFFERS ||--o| ASSIGNMENTS : becomes
```

| Relation | State and constraints |
| --- | --- |
| actors | UUID identity, isolated fleet, role, optional restaurant or customer coordinates, rider capacity |
| kitchens | One editable catalog per restaurant actor. Menu JSON, city and locality, photo index, availability and optimistic revision. Pickup remains on the actor. |
| locations | Rider primary key, last server receipt, capture time, latest coordinates, smoothed speed, GiST index over earth coordinates |
| slots | Composite key of rider and slot number, populated once when a rider is created |
| orders | Owner IDs, immutable pickup and destination, prices, status, payment flag and timestamps. Unique customer plus idempotency key |
| payments | Unique event ID, exact decimal amount, one successful event per order, late payments marked for review |
| dispatch_jobs | One scheduled row per open search or pending offer. Due time, misses, waiting flag and local demand signal |
| offers | Slot foreign key, expiry, optional partner order and distance at dispatch. Two partial unique indexes cover active states |
| assignments | Order primary key, unique accepted offer, rider and audit timestamp. Retained after completion |
| events | Append-only order timeline separate from replaceable GPS |
| rate_buckets | Shared virtual refill times by operation and identity. Legacy rate_windows remains for rollback |

The [SQL migration](migrations/001_dispatch.sql) is authoritative. Amounts use decimal currency units. Priced lines are summed on the server. The evaluator can instead supply a total. This is a payment and fulfillment exercise without a price catalog.

## Operational advice and simulation

The worker builds a min-heap of eligible riders after the radius decision. Distance and then rider ID provide a stable order. A busy row or failed slot recheck advances to the next candidate. Heap construction takes linear time in the returned candidates, with logarithmic cost per extraction. The worker and [staffing report](tomato/coverage.py) use the same indexed [candidate query and pressure calculation](tomato/pressure.py). The report requires an admin and a read-only repeatable-read transaction. It measures current pressure at the pickup, then measures the area surrounding up to three idle candidates beyond the normal radius. The donor calculation excludes riders already counted at the target. The [reserve rule](docs/BONUS.md#surge-and-overload) incorporates forecast error. This path cannot issue offers, change locations or adjust prices. A later report can observe a different level as demand and supply change.

The [comparison API](tomato/comparison.py) is enabled only for evaluation. It takes a bounded seed and a scenario name. The sole database write is the caller's quota. Three independent virtual clocks replay an identical generated workload. A simulated rider finishes its trip and returns to base before taking the next job. The route evaluator and pressure thresholds are shared with dispatch. Candidate pooling, virtual rider releases and the neighbouring reserve are experiment assumptions. The exact small-group [pairing experiment](scripts/route_lab.py) runs only from the command line. Neither experiment can publish a job.

When optional work reaches the local concurrency cap, support, comparisons and admin reports return a retry hint before taking a quota connection. The payment, acceptance and delivery handlers remain independent of this cap. Quota enforcement is atomic across processes. Local concurrency limits cannot protect against complete database exhaustion.

## The three walkthrough questions

**How do two workers avoid a double assignment?** A worker locks the order before reading its job. It searches for an online candidate, takes a nonblocking rider row lock, then checks slot availability and freshness again. A pending offer occupies the slot immediately. Unique partial indexes prohibit two active offers on an order or on the same rider slot, even across processes. Acceptance locks order, offer and rider in that order, checks a second accepted order with a nonblocking shared lock, updates only a valid pending offer, inserts one assignment, updates the order and removes the job in one transaction. Repeating a successful acceptance while active returns the same order. Delivery releases the slot. A later retry returns the delivered view only when the offer, rider and order match the immutable assignment. An expired, revoked or cancelled claim still fails.

**What if the rider taps at 31 seconds?** A pending offer must have an expiry strictly later than the database clock at the conditional update. A waiting transaction cannot rely on its start time. The API returns 409 even if the expiry callback has yet to run. Expired attempts are excluded for a minute. A late worker may delay reuse of a slot, but cannot revive the offer. Stale GPS after pickup suppresses ETA and flags operations without sending a second rider.

**How do locations scale?** 100 riders at five seconds per fix average 20 writes per second. One upsert per rider keeps the hot data set proportional to riders. Server time defines the 60-second cutoff. Capture times, when available, reject old or reordered updates. The [earthdistance](https://www.postgresql.org/docs/current/earthdistance.html) extension converts positions to three-dimensional coordinates. An indexed bounding cube narrows the candidates before exact spherical distance, then rider UUID breaks ties. At 5,000 riders the analogous target is 1,000 writes per second. Benchmark WAL, index churn and pool saturation before splitting by city or moving candidate lookup to Redis GEO. Keep slot allocation transactional.

## Order creation through READY

[orders.py](tomato/orders.py) checks quota in the statement that inserts the order and returns the order with its PLACED event. A concurrent duplicate can lose the insert race before the winning row is visible to its statement. A fresh read checks the request fingerprint and returns the current authorized order on a match. A payment can update the order and append an event only if it wins the receipt insert. A late payment on a cancelled order goes to review.

New orders require a saved restaurant pin and a destination from the request or the provisioned customer. Missing pins return 409 PICKUP_NOT_SET or 422 DELIVERY_REQUIRED. Retries compare the existing fingerprint before checking changed pins.

For an already paid PLACED order, one SQL statement charges the status quota, checks the owning restaurant and fleet, updates the order and returns its timeline with the ACCEPTED event. PostgreSQL rechecks the update predicates after a competing write. If the statement sees no eligible row, the normal transition locks the order without spending a second token. A fresh statement then sees any payment committed while waiting. For READY, a guarded update locks the paid ACCEPTED order, records its event and inserts the dispatch job in one SQL statement. The API publishes the job's database timestamp while holding the order lock, then commits after the broker acknowledges. If ACCEPTED is still in flight, the normal locked transition rechecks the committed state and its timeline. A worker that arrives early waits for the lock. If the transaction fails, a stray callback finds no matching committed job. The [same renderer](tomato/tracking.py) produces the write response and fresh reads. Already assigned orders still load live tracking and route data.

## GPS updates and queue repair

The quota and GPS upsert travel with BEGIN in a PostgreSQL pipeline. A failed queue publication rolls back the fix, quota and schedule. A stale or rejected fix cannot wake a job. An accepted fix checks the fleet's overdue and parked indexes before looking at slots. When repair is possible, the oldest overdue rows have priority. Capacity signals fill remaining places in creation order within the rider’s possible pickup radius. GPS uses a bounding cube as a prefilter. The claim checks exact distance against a fresh rider fix, including on slot release. The upper bound allows surge when enabled because local demand can change while a search waits. Overdue callbacks remain eligible anywhere in the fleet. Both scans skip locked jobs and only the worker can assign a rider.

The [fleet deadline index](migrations/003_fleet_due.sql) supports equality on fleet and a range on due time. The global due index still supports an unscoped local worker. A busy hosted database connection reuses its last successful health check for at most one second. No result or location data is cached. A recently checked connection can still fail during an operation. The normal transaction and retry rules apply.

The API reports time to response headers in Server-Timing. This includes application admission and database access. Network transit, provider routing before the application, and streaming the body are outside this interval.

## Work per request

- [GPS](tomato/tracking.py) and [ordinary polling](tomato/dispatch.py) apply the shared quota inside the statement that writes a fix or reads pending offers. A denied fix cannot refresh the rider. A successful fix only attempts to lock and wake jobs if there is spare capacity and eligible work. Queue repair and the fix commit together. Detailed polls use the same bucket.
- [Candidate search](tomato/pressure.py) reads recent expired riders once per order, checks occupied slots for nearby fresh riders, then computes exact distances for the remaining riders. Full riders contribute zero free slots. Demand and forecast counts share a statement snapshot. Grouping by pickup and time bucket reduces repeated distance calculations while retaining every order's weight.
- [Order](tomato/orders.py) and [assignment](tomato/dispatch.py) writes use PostgreSQL RETURNING to feed successful changes into their dependent writes. Duplicate creation reads the existing fingerprint in a new statement after the competing transaction commits. A failed acceptance creates no assignment, event or job deletion. Quota checks for these longer transactions commit separately.

## Reliability and policy

- **Payment.** Verify timestamp and HMAC over the exact bytes before parsing. The locked order, event insert and payment state commit together. Altered payloads and old signatures return 401. Duplicate event IDs, amounts that differ and second successful payments return 409. A valid first payment after cancellation enters review. No refund provider is connected.
- **Order state.** PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED. Only the owning restaurant can accept a paid order and mark it ready. Only the assigned rider can pick up or deliver. Customer cancellation is allowed at PLACED, restaurant cancellation at ACCEPTED and admin cancellation through READY. Cancellation closes reservations. The brief leaves cancellation policy open.
- **Queue.** READY creates a PostgreSQL job in the order transaction. On Vercel the producer waits for publication to [Vercel Queues](https://vercel.com/kb/guide/python-and-vercel-queues) before committing. This adds send latency to the request. Only a consumer matches riders. It locks the order, then checks the current job. If publication fails or its acknowledgement is lost, the transaction rolls back. A stray message for a rolled-back order finds no job. A disconnected worker also rolls back its offer, event and deadline together. Local consumers use [SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html) on due jobs.
- **Early and duplicate deliveries.** Scheduled messages carry the order ID and database deadline. A pending job uses the exact expiry of its 30-second offer. An early callback for that deadline requests redelivery after the remaining database time rounded up to whole seconds. A different deadline identifies an obsolete message, even when its replacement is already due. Immediate repair signals carry only an order ID and can drain a due job even after another ping has signalled it. They never start retries for future deadlines. An accepted or cancelled order has no job.
- **Lost deliveries.** Fresh GPS from a rider with an available slot or expired reservation wakes up to two jobs in that fleet. Releasing a slot wakes one. Jobs overdue by at least five seconds take priority, skipping locked rows. The transaction updates the deadline and publishes a replacement wakeup. Only a worker can expire the old reservation. Searches with no candidates back off from one to 30 seconds and park after 13 misses until capacity signals arrive. If the broker loses a delivery and there are no further signals, an operator can run the PostgreSQL consumer to drain due work.
- **Capacity and surge.** Count local READY orders without live offers and subtract all reserved or occupied slots from fresh rider capacity. Skip riders cooling down for this order. At two or more waiting orders and demand above free slots, expand from 3 to 6 km. Preserve nearest eligible ordering. The latest pressure snapshot is stored on the job and copied into each offer decision. Forecasts remain advisory.
- **Optional batches.** The worker proposes a route at reservation. The rider's second acceptance rechecks eligibility and fixes the stop order. The worker and acceptance path both read the other order with a nonblocking shared lock. Otherwise an insert referencing the other order could wait for a transaction that itself needs the rider lock. If the row is busy, the offer can use an independent slot. Independent ETAs exclude time spent serving unrelated work.
- **Time budgets.** Both decisions use one PostgreSQL statement time for the two orders and their earliest PLACED and READY events. Each candidate must save at least 10% distance, add at most three minutes per order and leave both customers enough time under their separate freshness and delivery targets. Missing or contradictory clocks rule out a shared route. Proposal and confirmation estimates live in the existing private `offers.decision` JSON. See [policy, settings and examples](docs/BONUS.md#protecting-each-customers-time).
- **Customer projection.** Two currently accepted offers with a confirmed plan establish the stop order. The live additional estimate is the remaining shared ETA minus the direct ETA for this customer at the same GPS fix and speed, floored at zero. Stale GPS suppresses both estimates. A closed or cancelled earlier delivery removes the notice. Customer explanations omit shared distances, savings, route arrays, identities and time budgets. The authorized support renderer uses the same snapshot and names no other customer.
- **Admission.** [PostgreSQL token buckets](tomato/limits.py) enforce operation-specific quotas across replicas. A local semaphore limits support and reporting concurrency. Responses carry retry hints on quota or concurrency rejection. SSE charges at connection time. Internal snapshot refreshes use the authenticated identity without consuming the read quota.
- **ETA.** Add the remaining legs, including pickup before collection and any earlier drop, then apply a 1.25 path factor. Divide by a rolling speed estimate, initialized at 22 km/h with a 2 m/s floor. Add 60 seconds per remaining handoff. These are configurable or explicit heuristics, not measured road traffic. The estimate is null without fresh assigned GPS and zero on delivery.
- **Support.** Local time and delay rules plus a multinomial Naive Bayes classifier choose an allowlisted tool. An external selector is optional. Identity and order ID come only from the authorized request. Tools share one database snapshot and return facts. The response renderer never executes or displays generated instructions. No traffic diagnosis is available from GPS alone.
- **Boundaries.** Each call to the evaluation actor endpoint creates a separate fleet. The web app uses this same contract and can reuse a fleet for a second delivery from the same pickup. There is no public admin signup. Shared test signing credentials and self-service actors belong only on the evaluation deployment. Access tokens live in the demo browser for six hours. Treat rider links as credentials and avoid personal customer data. Add identity onboarding, retention and cleanup jobs, per-city metrics and routing before real commercial use.

[Design sources](docs/DESIGN.md) · [Test evidence](docs/TEST_RESULTS.md)


## Browser sign-in

The private account manifest links email addresses to scrypt password hashes, roles, actor IDs and one shared reviewer fleet. Login is rate-limited and provisions its configured actors and rider slots in one transaction. The public judge account uses a separate demo role. Its access token cannot authorize operating APIs.

Browser access tokens expire after ten minutes and live in memory. A seven-day refresh cookie is HttpOnly, SameSite Strict, and Secure on Vercel. PostgreSQL stores its digest and session family. Refresh locks the family row, spends the old digest and creates its successor in one transaction. Reuse of a spent digest revokes the family. Browser bearer tokens carry the family ID, so logout and reuse revoke subsequent bearer requests immediately. An already open tracking stream can continue until its connection closes. Browser Web Locks serialize refreshes across same-origin tabs. The grader's existing bearer tokens continue to use their original issuance and validation path.

The browser redirects from the verified role. The public judge and private admin can run isolated scenario fleets. Only private admin can read the live operations delay feed. Customer tracking opens the same authorized SSE endpoint as the evaluator. Rider live location requests a fresh device fix on a five-second loop while the rider tab is visible. Leaving the page stops new pings. The manual one-shot position option remains available.

## Marketplace handoff

The production migration runner seeds configured kitchen actors and menus once. Existing IDs preserve edits. Each account has a separate salted password hash. The browser session supplies the role, actor ID and fleet. A restaurant reads its own paid tickets and updates its own versioned menu. The public judge account can operate isolated evaluation scenarios. Only the private admin can request the cross-fleet monitor.

For kitchen checkout, [market.py](tomato/market.py) locks the current menu and pickup for shared reading until [orders.py](tomato/orders.py) commits the price snapshot and PLACED event. It rejects stale prices and closed kitchens. An exact idempotency retry checks the original fingerprint even after a menu edit. Menu validation takes linear time in menu size plus cart size. Storing a small menu together keeps the revision check atomic. A larger catalog would warrant normalized dish IDs and indexed text search.

The rider inbox computes the illustrative quote using recorded offer distance, order coordinates and the surge flag. It withholds the customer coordinates on pending offers. The navigation destination advances after pickup. The dashboard reads events and current location for a page of 40 orders. Visible pages use bounded polling, which trades a few seconds of freshness for simpler reconnects. The existing customer tracking channel continues to stream individual order changes.

## Live dispatch lab

The [scenario client](public/demo-engine.js) provisions one isolated evaluation fleet per run. It uses a customer credential per order, one restaurant and one or two riders. The [interface](public/live.js) keeps credentials in memory. The homepage sets a one-use session timestamp so an intentional launch can start a delivery. A direct link or reload only previews a scenario. The app never issues an admin token to the browser.

```mermaid
sequenceDiagram
    participant Lab as Browser
    participant API as Role APIs
    participant DB as PostgreSQL
    participant Q as Queue worker
    Lab->>API: Create fleet, orders and customer streams
    Lab->>API: Signed test payment via evaluation provider
    Lab->>API: Register rider positions and mark paid orders READY
    API->>DB: Persist orders, events and due jobs
    API->>Q: Publish work through queue
    Q->>DB: Reserve capacity or schedule another search
    Lab->>API: Read offers and exercise acceptance
    API->>DB: Verify expiry, custody and optional pairing
    loop Each simulated leg
        Lab->>API: Rider position
        API-->>Lab: Customer SSE fix and ETA
    end
    Lab->>API: Deliver and re-read every order
    API-->>Lab: Authoritative timelines
```

Server-side assignment, eligibility, expiry and cancellation rules are identical to the manual workspace. In the race scenario three READY calls overlap. Only two distinct reservations can exist for the one rider. The client checks the waiting order's assignment event against the first delivery event. It never chooses the winning orders. In the timeout case the browser clock only paces polling. A replacement offer, a rejected original claim and database events establish expiry.

The route plan records its actual minimum margin in the existing decision JSON. For an active pair, the rider or an admin may read a single order's margins and original ETA via its dispatch explanation. The client reads both orders separately. Older plans without a recorded minimum omit the field. No partner identifiers or margins are added to customer responses.

Only simulated GPS inputs are interpolated. Each movement waits for a matching or later server fix over SSE. A broken stream clears the displayed estimate and reconnects with a full snapshot. The browser rejects older timeline events and stale positions. Stop, page exit and the run deadline abort pending requests and readers. An interrupted run can leave committed rows in its isolated fleet. Unclaimed offers expire, inactive GPS ages out and unsuccessful searches eventually park. There is no background browser runner or privileged cleanup bypass.

### Lost demo responses

On a transport interruption the lab allows one more attempt for reads, the same keyed checkout, the same offer acceptance, a repeated point or a support question. It checks the customer snapshot before repeating a status transition. If that retry conflicts with a late commit, the stored status must match. Payment recovery is read-only. A successful payment in the order snapshot confirms the original operation. Fleet creation and payment are never automatically repeated. Explicit quota and application errors stop the run.

## Simulator transport and timing

The [benchmark driver](scripts/simulate.py) times the first scheduled order through the last READY acknowledgement. It separately reports the launch span, remaining time after the last launch and server event spans. It continues to verify payment, order history, counts and slot limits after the timed phase. Its [transport](scripts/transport.py) uses 27 normal connections and nine reserved for slow requests. Neither policy changes the hosted assignment worker or the deadlines on real offers.

The driver admits a single delayed duplicate on the first attempt of a known replay-safe operation. Both attempts use the same input. Creation has the same key, payments retain the signed event, status conflicts are checked against the stored order, acceptance is idempotent for the same rider and offer, and duplicate location reports carry the original capture time. Provisioning has no replay identity and is excluded. Cancelling a local wait cannot undo a server commit. Server-side invariants still apply. See the [measurements and trade-offs](docs/BENCHMARKS.md#5-why-36-requests-timed-out).
