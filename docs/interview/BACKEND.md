# How did you speed up real dispatch?

**How did you choose where to start?**

I counted requests and database calls. GPS and offer polling made up 5,594 of 7,296 sends in the baseline. In [tracking.py](../../tomato/tracking.py), [limits.py](../../tomato/limits.py) and [dispatch.py](../../tomato/dispatch.py), I made the shared quota decision gate the GPS write or ordinary poll in one SQL statement. Rejected fixes leave the previous location untouched. A rider with spare capacity can still wake a stalled search.

**How did you reduce search work?**

In [pressure.py](../../tomato/pressure.py), I load the order's cooldown list once and remove full riders before calculating exact distances. I group repeated pickups by location and time bucket, then sum their counts inside the true radius. This preserves demand even if a restaurant has many orders. For n remaining candidates, heap construction costs O(n) and trying k riders adds O(k log n). The database still checks slot occupancy.

**What if two requests race?**

In [orders.py](../../tomato/orders.py) and [dispatch.py](../../tomato/dispatch.py), I base follow-up writes on the rows that won the conditional insert or update. An expired offer or stale fix cannot create an assignment. Order and rider locks plus unique slot constraints still protect concurrent requests. [test_backend.py](../../tests/test_backend.py) checks rollback, quota isolation, cooldowns and grouped counts.

**How did you verify it?**

[profile_backend.py](../../scripts/profile_backend.py) counted 10,640 application SQL calls before and 7,300 after on the same local scenario. I also measure READY to first offer separately from the rider poll, network time and client launch schedule. [Benchmark details](../BENCHMARKS.md#6-backend-query-cost).
