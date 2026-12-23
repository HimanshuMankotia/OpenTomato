# Why did 36 socket reads time out together?

[transport.py](../../scripts/transport.py) · [simulate.py](../../scripts/simulate.py) · [test_simulator.py](../../tests/test_simulator.py)

**How did you isolate the failure?**

I sampled the [Windows TCP counters](https://learn.microsoft.com/en-us/windows/win32/api/mstcpip/ns-mstcpip-tcp_info_v0). Across [four initial waves](../BENCHMARKS.md#8-tcp-stalls-and-gps-latency) and [one repeat](../BENCHMARKS.md#windows-repeat-on-the-same-release), every reused socket had outstanding bytes and a new TCP timeout episode. Retransmitted bytes grew by five times the outstanding amount. The pool had exactly 36 connections, so later requests queued until the eight-second read timeout released capacity. I could identify the stall, but neither the failing hop nor the direction of loss.

**What happens on retry?**

I preserve checkout keys, payment bytes and GPS capture times. I read back an ambiguous status or payment. The uniform comparison disables speculative copies and counts every ordinary retry. The optional adaptive client can send a delayed duplicate for replay-safe operations. That costs extra traffic.

**Why did the last response miss two minutes?**

Uniform pacing leaves 400 ms for four dependent requests. The optimized Windows run spent about 1.02 seconds outside the measured handlers on the last order alone. The Vercel client finished the same four calls in 177 ms. I count the final response and report [checkout work](CHECKOUT.md) separately from transport time.
