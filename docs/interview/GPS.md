# Why did GPS p95 get worse?

**How did you separate the causes?**

I timed each fix from the first attempt, then measured time before send and time after send. A burst of 100 initial fixes shares 36 connections. A stalled connection also queues other riders. In one trace, 2,151 moving fixes outside the stall and recovery window had a p95 of 309 ms. The overall p95 including startup and retries was 1,019 ms.

**What did the backend waste?**

[tracking.py](../../tomato/tracking.py) checked capacity and searched unrelated fleets on every fresh fix. I added [003_fleet_due.sql](../../migrations/003_fleet_due.sql), checked the two job indexes first and skipped capacity checks when there was nothing to wake. PostgreSQL can seek to the fleet in logarithmic time. Work after the seek depends on how many rows are eligible or locked.

**How do you keep repair fair?**

In [dispatch.py](../../tomato/dispatch.py) I claim the oldest overdue jobs, then fill the remaining places from waiting searches in creation order. I skip locked jobs and leave assignment to the worker. A failed publish rolls back the GPS update and quota. [test_backend.py](../../tests/test_backend.py) exercises both paths.

**Can an index fix 36 timeouts?**

I saw every connection in a full pool enter TCP retransmission timeout. The server cannot acknowledge an HTTP operation it never receives. I use the application timing in [app.py](../../app.py) and the connection counters together to distinguish that failure from a slow query.
