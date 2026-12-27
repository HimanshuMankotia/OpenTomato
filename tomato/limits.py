"""Shared token budgets and a separate local concurrency ceiling for optional work."""

import os
from contextlib import contextmanager
from threading import BoundedSemaphore

from .core import HOSTED, Error, standalone

# (tokens per minute, burst). One restaurant may legally serve the whole simulator.
BUDGETS = {
    "eval": (60, 60),
    "login": (8, 8),
    "signup": (2, 4),
    "order": (500, 500),
    "gps": (120, 30),
    "support": (15, 15),
    "accept": (120, 60),
    "details": (1200, 500),
    "track": (60, 15),
    "offers": (300, 100),
    "status": (1200, 600),
    "analytics": (60, 20),
    "comparison": (30, 10),
}
POOL_SIZE = int(os.getenv("POOL_SIZE", "6" if HOSTED else "20"))
_optional = BoundedSemaphore(max(1, POOL_SIZE // 2))


@contextmanager
def optional_work():
    """Keep support and analytics from occupying the entire local connection pool."""
    if not _optional.acquire(blocking=False):
        raise Error(503, "BUSY", "Support and reporting are busy. Retry shortly.", retry_after=2)
    try:
        yield
    finally:
        _optional.release()


# A token is an interval of virtual time. Rejections leave next_at unchanged.
# Hot handlers embed this same statement as a CTE, gating their work on retry_after.
BUDGET_SQL = """
    INSERT INTO rate_buckets AS b (bucket,next_at)
    VALUES (%s,statement_timestamp()+make_interval(secs=>%s))
    ON CONFLICT (bucket) DO UPDATE SET
        next_at=CASE WHEN b.next_at<=statement_timestamp()+make_interval(secs=>%s)
            THEN greatest(b.next_at,statement_timestamp())+make_interval(secs=>%s)
            ELSE b.next_at END,
        retry_after=greatest(0,ceil(extract(epoch FROM
            b.next_at-statement_timestamp()-make_interval(secs=>%s)))::int)
    RETURNING retry_after"""


def budget_args(kind, identity):
    rate, burst = BUDGETS[kind]
    step = 60 / rate
    allowance = step * (burst - 1)
    return f"{kind}:{identity}", step, allowance, step, allowance


def check_budget(row):
    wait = row["retry_after"]
    if wait:
        raise Error(429, "RATE_LIMITED", f"Too many requests. Retry in {wait}s.", retry_after=wait)


def limit(kind, identity):
    """Use an independent transaction before long work or an ownership check."""
    check_budget(standalone(BUDGET_SQL, *budget_args(kind, identity)))
