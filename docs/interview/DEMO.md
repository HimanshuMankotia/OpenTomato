# How does the customer see the same delivery as the rider?

[app.js](../../public/app.js) · [app.py](../../app.py) · [tracking.py](../../tomato/tracking.py) · [overview.cjs](../../tests/browser/overview.cjs) · [pairing.cjs](../../tests/browser/pairing.cjs)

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
