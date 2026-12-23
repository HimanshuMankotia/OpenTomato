# Why did 36 socket reads time out together?

[transport.py](../../scripts/transport.py) · [simulate.py](../../scripts/simulate.py) · [test_simulator.py](../../tests/test_simulator.py)

**How did you isolate the failure?**

I traced connection reuse, queue time and sends. Two waves each occupied all 36 pooled connections. Fresh health and static requests succeeded during both waves. That isolated a shared transport stall. On a later [uniform repeat](../BENCHMARKS.md#7-uniform-hosted-backend-comparison), all 36 pooled reads timed out. Vercel recorded 57 successful queue callbacks and zero public API requests during five seconds of the gap. I cannot identify the exact failing network hop.

**How do you keep orders moving?**

I reserve nine connections for one delayed, replay-safe duplicate per slow operation. The trigger tracks recent p95 latency. A successful copy releases the caller and cancels outstanding work. I preserve order keys, payment bytes and GPS capture times. Provisioning runs once. The trade-off is extra traffic.

**Why did the last response miss two minutes?**

Uniform pacing left 400 ms for four dependent requests. I reserve recent p95 completion time plus its spread above the median and divide the remaining time across pending launches. Sorting a fixed window of w observations takes O(w log w) time and O(w) space. The measured interval still includes the last READY response.