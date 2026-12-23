# How do you explain another stop without exposing the customer?

[tracking.py](../../tomato/tracking.py) · [support.py](../../tomato/support.py) · [earlier.cjs](../../tests/browser/earlier.cjs)

**When do you show an earlier stop?**

I require two accepted, active assignments and a confirmed shared route. I remove completed legs and recalculate the remaining travel and handoff time. I compare that ETA with a direct trip from the same rider position and speed. With at most two orders, this work is constant per snapshot.

**What if the first order closes or GPS goes stale?**

A delivered or cancelled partner drops out of the next snapshot. Stale GPS means the ETA is unavailable. Reconnecting viewers get a fresh authorised snapshot.

**What can the second customer learn?**

They can see their extra wait and whether an earlier stop remains. I keep the partner's identity, address, order ID and deadline private. Support uses the same confirmed order facts.
