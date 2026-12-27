# How does the customer see the same delivery as the rider?

[app.js](../../public/app.js) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [overview.cjs](../../tests/browser/overview.cjs) · [pairing.cjs](../../tests/browser/pairing.cjs)

**How does a customer pay the right kitchen at the price they saw?**

The customer chooses one restaurant. [market.js](../../public/market.js) keeps the cart tied to that restaurant. [market.py](../../tomato/market.py) checks the current dish prices and quantities, locks the menu and pickup during checkout, and calculates the amount on the server. A conflicting edit requires the customer to review the cart. [orders.py](../../tomato/orders.py) keeps the purchase snapshot and compares the request fingerprint on a retry. A price change after a successful order cannot change that order's total. The kitchen inbox filters by its authenticated actor and confirmed payment. The rider sees a pickup and a distance-based estimate first. Acceptance enables directions for that delivery.

**How can judges try the admin console without seeing private deliveries?**

[accounts.py](../../tomato/accounts.py) checks the selected role against the account and gives the public login a separate demo role. It can run an isolated evaluation fleet. The private operations API requires admin authority on every request. [login.cjs](../../tests/browser/login.cjs) checks direct API denial and the browser redirect. It also verifies that logout invalidates an existing bearer. The server pays for an indexed session lookup per browser request to enforce revocation before JWT expiry.

**How do you know each browser acts on the same order?**

Two orders can have the same total, and a rider can have two jobs. [role-flow.cjs](../../tests/browser/role-flow.cjs) reads the checkout response and matches the displayed ID prefix in each workspace. It scans visible rows in linear time. An ambiguous match fails the test instead of selecting the first row.

**What drives the progress bar?**

I map each server status to one of five stages. Payment and rider assignment have their own labels because neither changes the kitchen stage. I hide the bar on cancellation. I redraw the five steps only when status changes, so a new GPS fix costs no progress updates. Rendering the full event history still costs linear time in the event count.

**How do you recover after losing the network?**

I pause the displayed ETA on disconnect. Every new stream starts with a complete snapshot. I reject earlier timeline IDs and older fixes for the same event. A hidden tab closes its stream and pauses offer polling and GPS retries. On return it reconnects and checks the latest state. The rider countdown uses the offer expiry, and the database makes the final acceptance decision even if the phone clock is wrong.

**What is simulated?**

In the manual workspace, the guide creates no actors. Its sample pins are editable. Movement comes from GPS or an explicitly submitted position. In the [live lab](../../public/live.js), [demo-engine.js](../../public/demo-engine.js) supplies test orders and simulated pings around a chosen point. A fix moves the assigned rider only after the order stream reports it. Both modes show direct distance.

**How can I tell the demo actually worked?**

I could animate a fixed sequence, but that would still show success after a lost worker message. Instead I wait for real offers, verify signed test payment and compare delivery events against the final API reads. For three simultaneous orders I check that one waits, then compare its assignment event with the release event. For timeout I wait for a second offer, try the old one and require an expiry conflict. The [browser checks](../../tests/browser/live.cjs) also drop a stream, stop and restart a run, reject a payment and exercise a quota response.

**What if the server commits a payment but the browser loses the reply?**

I read the customer’s order and check its payment status. If it succeeded I continue without issuing a second payment. A checkout retry reuses its idempotency key. A transition retry first checks the stored status. These checks are bounded to one extra attempt per retryable request. A quota rejection remains visible.

**How do you explain the batch without disclosing another customer's trip?**

[routing.py](../../tomato/routing.py) records the timing minimum used at acceptance. [tracking.py](../../tomato/tracking.py) returns a single order's confirmation estimates to its assigned rider or admin. The lab uses that rider role for both reads. It verifies both margins before showing the shared plan. For two drops, checking both sequences takes constant work. The event checks and trace storage grow linearly with the events observed in the bounded run. The larger throughput test is separate.
