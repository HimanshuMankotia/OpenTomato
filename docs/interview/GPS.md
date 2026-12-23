# Why did GPS p95 get worse?

**How did you separate the causes?**

I timed each fix from its first attempt. The [Windows p95](../BENCHMARKS.md#windows-repeat-on-the-same-release) rose from 1,052 to 1,482 ms. There were 30 more fixes over one second. Seven came from startup, 14 from additional retries and nine from additional queued fixes. The second stall arrived after riders had filled their slots and stopped polling, leaving more GPS writes exposed. Successful GPS handler p95 changed from 15.1 to 15.2 ms.

**What did the backend waste?**

[tracking.py](../../tomato/tracking.py) checked capacity and searched unrelated fleets on every fresh fix. I added [003_fleet_due.sql](../../migrations/003_fleet_due.sql), checked the two job indexes first and skipped capacity checks when there was nothing to wake. PostgreSQL can seek to the fleet in logarithmic time. Work after the seek depends on how many rows are eligible or locked.

**How do you keep repair fair?**

In [dispatch.py](../../tomato/dispatch.py) I claim the oldest overdue jobs, then fill the remaining places from waiting searches in creation order. I skip locked jobs and leave assignment to the worker. A failed publish rolls back the GPS update and quota. [test_backend.py](../../tests/test_backend.py) exercises both paths.

**Can an index fix 36 timeouts?**

No. The index reduced median shared buffer hits from 50 to 15 in a local case with 759 unrelated jobs. I used [app.py](../../app.py) to time the successful handlers and [socket counters](TIMEOUTS.md) to diagnose the missing responses. A timeout alone cannot tell me whether an operation committed.
