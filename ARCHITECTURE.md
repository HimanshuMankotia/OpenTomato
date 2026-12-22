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
    API->>DB: Lock order, insert dispatch job
    API->>Q: Publish order ID and database deadline
    Q-->>API: Message accepted
    API->>DB: Save READY and event, commit
    API-->>K: READY response
    Q->>W: Deliver at least once
    W->>DB: Lock order, check due job, rank nearby riders
    alt Free slot
        W->>DB: Lock rider, reserve slot, record offer
        W->>Q: Schedule check tagged with offer expiry
        W->>DB: Commit reservation
        R->>API: Poll active offers
        alt Acceptance before deadline
            R->>API: Accept offer
            API->>DB: Lock, check DB clock, assign, remove job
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
| locations | Rider primary key, last server receipt, capture time, latest coordinates, smoothed speed, GiST index over earth coordinates |
| slots | Composite key of rider and slot number, populated once when a rider is created |
| orders | Owner IDs, immutable pickup and destination, prices, status, payment flag and timestamps. Unique customer plus idempotency key |
| payments | Unique event ID, exact decimal amount, one successful event per order, late payments marked for review |
| dispatch_jobs | One scheduled row per open search or pending offer. Due time, misses, waiting flag and local demand signal |
| offers | Slot foreign key, expiry, optional partner order and distance at dispatch. Two partial unique indexes cover active states |
| assignments | Order primary key, unique accepted offer, rider and audit timestamp. Retained after completion |
| events | Append-only order timeline separate from replaceable GPS |
| rate_windows | Shared counters per actor or evaluation client address |

The [SQL migration](migrations/001_dispatch.sql) is authoritative. Amounts use decimal currency units. Priced lines are summed on the server. The evaluator can instead supply a total. This is a payment and fulfillment exercise without a price catalog.

## The three walkthrough questions

**How do two workers avoid a double assignment?** A worker locks the order before reading its job. It searches for an online candidate, takes a nonblocking rider row lock, then checks slot availability and freshness again. A pending offer occupies the slot immediately. Unique partial indexes prohibit two active offers on an order or on the same rider slot, even across processes. Acceptance locks order then offer, updates only a valid pending offer, inserts one assignment, updates the order and removes the job in one transaction. Repeating a successful acceptance while active returns the same order. A completed order keeps its audit row and releases its slot.

**What if the rider taps at 31 seconds?** A pending offer must have an expiry strictly later than the database clock at the conditional update. A waiting transaction cannot rely on its start time. The API returns 409 even if the expiry callback has yet to run. Expired attempts are excluded for a minute. A late worker may delay reuse of a slot, but cannot revive the offer. Stale GPS after pickup suppresses ETA and flags operations without sending a second rider.

**How do locations scale?** 100 riders at five seconds per fix average 20 writes per second. One upsert per rider keeps the hot data set proportional to riders. Server time defines the 60-second cutoff. Capture times, when available, reject old or reordered updates. The [earthdistance](https://www.postgresql.org/docs/current/earthdistance.html) extension converts positions to three-dimensional coordinates. An indexed bounding cube narrows the candidates before exact spherical distance, then rider UUID breaks ties. At 5,000 riders the analogous target is 1,000 writes per second. Benchmark WAL, index churn and pool saturation before splitting by city or moving candidate lookup to Redis GEO. Keep slot allocation transactional.

## Reliability and policy

- **Payment.** Verify timestamp and HMAC over the exact bytes before parsing. The locked order, event insert and payment state commit together. Altered payloads and old signatures return 401. Duplicate event IDs, amounts that differ and second successful payments return 409. A valid first payment after cancellation enters review. No refund provider is connected.
- **Order state.** PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED. Only the owning restaurant can accept a paid order and mark it ready. Only the assigned rider can pick up or deliver. Customer cancellation is allowed at PLACED, restaurant cancellation at ACCEPTED and admin cancellation through READY. Cancellation closes reservations. The brief leaves cancellation policy open.
- **Queue.** READY creates a PostgreSQL job in the order transaction. On Vercel the producer waits for publication to [Vercel Queues](https://vercel.com/kb/guide/python-and-vercel-queues) before committing. This adds send latency to the request. Only a consumer matches riders. It locks the order, then checks the current job. If publication fails or its acknowledgement is lost, the transaction rolls back. A stray message for a rolled-back order finds no job. A disconnected worker also rolls back its offer, event and deadline together. Local consumers use [SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html) on due jobs.
- **Early and duplicate deliveries.** Scheduled messages carry the order ID and database deadline. A pending job uses the exact expiry of its 30-second offer. An early callback for that deadline requests redelivery after the remaining database time rounded up to whole seconds. A different deadline identifies an obsolete message, even when its replacement is already due. Immediate repair signals carry only an order ID and can drain a due job even after another ping has signalled it. They never start retries for future deadlines. An accepted or cancelled order has no job.
- **Lost deliveries.** Fresh GPS from a rider with an available slot or expired reservation wakes up to two jobs in that fleet. Releasing a slot wakes one. Jobs overdue by at least five seconds take priority, skipping locked rows. The transaction updates the deadline and publishes a replacement wakeup. Only a worker can expire the old reservation. Searches with no candidates back off from one to 30 seconds and park after 13 misses until capacity signals arrive. If the broker loses a delivery and there are no further signals, an operator can run the PostgreSQL consumer to drain due work.
- **Capacity and surge.** Local demand counts due or waiting orders inside the normal radius. If demand exceeds both one and the free local slots, the allowed search expands from 3 to 6 km by default. Matching still takes the nearest eligible unlocked rider. Each pending or accepted offer uses one slot, including orders from another restaurant and additional orders received after pickup.
- **Optional batches.** For a two-slot rider the worker links a pair only when both orders share a pickup, neither has been collected and the detour fits the configured limit. Otherwise the second slot carries an independent order with its own ETA and no stop number. This estimate does not model time spent serving the other independent job. A cancelled or replaced reservation cannot become a partner through an old link. A qualifying route compares both drop sequences with a default detour cap of five estimated minutes, including one handoff.
- **Tracking.** A bearer-authenticated fetch consumes SSE. The server polls a compact per-order snapshot every 800 ms and releases its database connection between polls. It sends changed snapshots, 12-second heartbeats and rotates streams after 50 seconds. Reconnects receive the full timeline and latest fix. Status history survives reconnects, intermediate GPS pings may be coalesced. For large fanout, replace polling with a shared event relay. A session-pooled LISTEN socket per viewer would exhaust connections.
- **Device recovery.** After a network interruption, viewers see the last position and a paused ETA until a new snapshot arrives. A 20-second silence ends a stalled stream. The client ignores older timeline events or location responses. A rider's GPS loop retries transient failures with a fresh reading. Stopping sharing aborts the active upload and invalidates late callbacks. Permission denial requires a new user action.
- **ETA.** Add the remaining legs, including pickup before collection and any earlier drop, then apply a 1.25 path factor. Divide by a rolling speed estimate, initialized at 22 km/h with a 2 m/s floor. Add 60 seconds per remaining handoff. These are configurable or explicit heuristics, not measured road traffic. The estimate is null without fresh assigned GPS and zero on delivery.
- **Support.** A local multinomial Naive Bayes classifier or optional external tool selector chooses an allowlisted tool. Identity and order ID come only from the authorized request. Tools share one database snapshot and return facts. The response renderer never executes or displays generated instructions. No traffic diagnosis is available from GPS alone.
- **Boundaries.** Each call to the evaluation actor endpoint creates a separate fleet. The web app uses this same contract and can reuse a fleet for a second delivery from the same pickup. There is no public admin signup. Shared test signing credentials and self-service actors belong only on the evaluation deployment. Access tokens live in the demo browser for six hours. Treat rider links as credentials and avoid personal customer data. Add identity onboarding, retention and cleanup jobs, per-city metrics and routing before real commercial use.

[Design sources](docs/DESIGN.md) · [Test evidence](docs/TEST_RESULTS.md)
