# When should two orders travel together?

[routing.py](../../tomato/routing.py) · [dispatch.py](../../tomato/dispatch.py) · [test_deadlines.py](../../tests/test_deadlines.py)

**What am I optimising?**

I minimise total travel among feasible routes. I check both drop orders for one restaurant. With nearby pickups enabled, I also try both pickup orders. The search has at most four shared routes, so it takes constant time and space for capacity two.

**What rules out a shorter route?**

I compare each customer's ETA with a direct delivery. By default I require 10% distance savings, at most three minutes of extra delay and a minute left on both deadlines. Freshness counts from READY. The delivery target counts from PLACED and includes preparation. These are configurable estimates.

**What if the second meal is late?**

I send the first offer immediately. I recheck both meals at acceptance. An unready, picked-up, cancelled or locked partner, missing timestamps or expired time budget leaves the jobs independent. I preserve the first assignment.
