# How do you pick a rider when several workers compete?

[pressure.py](../../tomato/pressure.py) · [dispatch.py](../../tomato/dispatch.py) · [test_bonus.py](../../tests/test_bonus.py)

**How do you find the nearest rider?**

I use a spatial index to find riders inside a bounding box, then calculate spherical distance to discard the corners. I exclude stale GPS, full riders, cooldowns and riders outside the current radius. I build a min-heap ordered by distance and break ties with rider ID.

**What happens if another worker gets there first?**

I try a nonblocking row lock. If the nearest rider is locked, I take the next candidate. After locking, I check location age, radius and free slots again. Database constraints prevent two workers from reserving the same slot. An offer expires after 30 seconds. A location becomes stale at 60 seconds.

**What does it cost?**

Given n returned candidates, heap construction takes O(n) time and space. Trying k riders adds O(k log n). Trying every rider can take O(n log n), excluding database work. I checked the result against full sorting in 200 generated cases.
