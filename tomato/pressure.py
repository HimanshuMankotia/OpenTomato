"""A zone is the indexed circle around this pickup, scoped to its evaluation fleet."""

import os
from heapq import heapify, heappop

from .core import RADIUS, SURGE_RADIUS

SURGE_ENABLED = os.getenv("ENABLE_SURGE", "true").lower() in ("true", "1")
MIN_RUSH = max(1, int(os.getenv("SURGE_MIN_ORDERS", "2")))


def forecast(counts):
    """Predict READY arrivals in the next five minutes. Missing trailing bins are zero."""
    if not counts or max(counts) < 2:
        return None
    previous = None
    estimate = counts[max(counts)]
    for age in reversed(range(max(counts))):
        previous = estimate
        estimate = 0.4 * counts.get(age, 0) + 0.6 * estimate
    return dict(
        next_5m=round(estimate, 2), last_absolute_error=round(abs(previous - counts.get(0, 0)), 2)
    )


def pressure(waiting, free, prediction=None):
    level = (
        "CRITICAL"
        if waiting and not free
        else "SURGE"
        if waiting >= 2 * free and waiting
        else "BUSY"
        if waiting > free
        else "NORMAL"
    )
    expanded = SURGE_ENABLED and waiting >= MIN_RUSH and waiting > free and SURGE_RADIUS > RADIUS
    return dict(
        level=level,
        waiting=waiting,
        free_slots=free,
        ratio=round(waiting / free, 2) if free else None,
        expanded=expanded,
        radius_m=SURGE_RADIUS if expanded else RADIUS,
        forecast=prediction,
    )


def measure(c, params, candidates):
    # Count READY work without a live offer. A worker may be retrying one
    # expired offer before its replacement has been written.
    row = c.execute(
        """
        SELECT count(*) AS n FROM orders o JOIN dispatch_jobs j ON j.order_id=o.id
        WHERE o.status='READY' AND o.rider_id IS NULL AND o.fleet=%(fleet)s
        AND NOT EXISTS (SELECT FROM offers f WHERE f.order_id=o.id AND f.state='PENDING'
                        AND f.expires_at>statement_timestamp())
        AND ll_to_earth(o.pickup_lat,o.pickup_lng)<@earth_box(ll_to_earth(%(y)s,%(x)s),%(r)s)
        AND earth_distance(ll_to_earth(o.pickup_lat,o.pickup_lng),ll_to_earth(%(y)s,%(x)s))<=%(r)s
        """,
        params,
    ).fetchone()
    free = sum(r["free"] for r in candidates if r["metres"] <= RADIUS and not r["cooling"])
    # Forecast in shadow mode. Keep immature or noisy history out of live matching.
    history = c.execute(
        """WITH boundary AS (
             SELECT date_bin('5 minutes',statement_timestamp(),timestamptz '2000-01-01 UTC') AS cut)
        SELECT ceil(extract(epoch FROM cut-e.at)/300)::int-1 AS age,count(*) AS n
        FROM boundary, events e JOIN orders o ON e.order_id=o.id
        WHERE e.event='READY' AND o.fleet=%(fleet)s AND e.at>=cut-interval '30 minutes' AND e.at<cut
        AND earth_distance(ll_to_earth(o.pickup_lat,o.pickup_lng),ll_to_earth(%(y)s,%(x)s))<=%(r)s
        GROUP BY age""",
        params,
    ).fetchall()
    return pressure(row["n"], free, forecast({i["age"]: i["n"] for i in history}))


def nearest_eligible(candidates, radius):
    """Nearest first. Only extract more riders if reservation races lose a slot."""
    queue = [
        (r["metres"], r["id"], r)
        for r in candidates
        if r["free"] > 0 and not r["cooling"] and r["metres"] <= radius
    ]
    heapify(queue)
    while queue:
        yield heappop(queue)[2]


def nearby(c, params):
    # The bounding cube uses the GiST index. The spherical distance removes corner false positives.
    return c.execute(
        """
        SELECT a.id,a.capacity,l.lat,l.lng,earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%(y)s,%(x)s)) AS metres,
        a.capacity-(SELECT count(*) FROM offers f WHERE f.rider_id=a.id
            AND state IN ('ACCEPTED','PENDING')) AS free,
        EXISTS(SELECT 1 FROM offers WHERE order_id=%(id)s AND rider_id=a.id
            AND expires_at>now()-interval '60 seconds' AND state='EXPIRED') AS cooling
        FROM locations l JOIN actors a ON a.id=l.rider_id
        WHERE a.fleet=%(fleet)s AND l.seen>statement_timestamp()-interval '60 seconds'
          AND ll_to_earth(l.lat,l.lng) <@ earth_box(ll_to_earth(%(y)s,%(x)s),%(wide)s)
          AND earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%(y)s,%(x)s))<=%(wide)s""",
        params,
    ).fetchall()
