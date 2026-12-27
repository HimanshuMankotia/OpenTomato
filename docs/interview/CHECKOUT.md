# How did you shorten checkout without changing the client?

**Where was the extra work?**

In [orders.py](../../tomato/orders.py) I returned the new order and event from the insert, gated payment on a single winning receipt, and wrote the kitchen change, event and optional dispatch job together. A new order through READY went from 14 SQL calls to 9. The four HTTP requests still run in sequence.

**How do you handle races?**

A duplicate checkout reads the winning fingerprint in a new statement. A matching retry gets the current state. A different payload gets a conflict. I lock the order before reading prior events so a concurrent payment cannot disappear from the timeline. A cancelled order sends a late payment to review.

**What if the queue fails?**

[dispatch.py](../../tomato/dispatch.py) publishes before commit. A lost acknowledgement rolls back READY, its event and the job. A stray delivery finds no matching committed job. Only the worker selects a rider.

**How did you check it?**

[test_backend.py](../../tests/test_backend.py) compares write responses with fresh reads, races 16 READY requests and replays a late payment. [profile_backend.py](../../scripts/profile_backend.py) counts SQL calls. I measure the final client acknowledgement separately because it includes the network.

**How did you shorten the critical path again?**

In [orders.py](../../tomato/orders.py) the quota result now gates the create in the same SQL statement. A rejected request has no PLACED event. Duplicate requests still use the winning fingerprint. The four requests now use eight SQL calls. For READY, I hold the order lock while the SQL write and broker call overlap. Both use the same database timestamp. An early callback waits for the lock. If the transaction fails, the callback finds no matching committed job.

**What changed in the December 27 review?**

For an already paid order the restaurant's ACCEPTED call now spends the status token, updates the owned PLACED order and records its event in one SQL statement. That brings the common checkout path from eight SQL calls to six. A payment still committing can be invisible to that statement. The fallback takes the order lock and reads the committed timeline without charging the quota again. The four HTTP requests remain sequential.

**How does the current READY path work?**

When the restaurant's acceptance has committed, the READY update checks ownership, fleet, payment and state. That update takes the order lock. The same SQL statement records the event and dispatch job. The API waits for the queue to acknowledge the database deadline before committing. A competing acceptance that was invisible to the first statement gets a locked recheck. Across 220 test orders, the entire checkout used five application SQL calls, including the separate READY quota check. The four sequential HTTPS calls still determine how much time the network adds. See the [production timing comparison](../TEST_RESULTS.md#live-fixed-pacing-dispatch-on-december-27).
