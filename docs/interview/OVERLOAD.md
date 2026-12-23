# How do you protect delivery during a traffic spike?

[limits.py](../../tomato/limits.py) · [app.py](../../app.py) · [simulate.py](../../scripts/simulate.py)

**How do several app instances enforce one quota?**

I use a time-based token bucket, also called GCRA. Each caller and operation has a database timestamp representing when its bucket will refill. An atomic update advances it by one request interval only when the burst allowance permits. Otherwise I return HTTP 429 with a retry interval. Each bucket uses constant state. Concurrent callers can contend on its row.

**Why is a rate limit insufficient?**

A few slow requests can occupy every connection. A process-local semaphore bounds support and reporting work. Excess optional requests get 503. Payment, acceptance and delivery bypass that semaphore. A database outage can still affect all three.

**How do retries avoid duplicates?**

The simulator uses bounded backoff with jitter, respects retry hints and preserves order keys and signed payment bytes. It reconciles ambiguous status and payment responses against stored state.
