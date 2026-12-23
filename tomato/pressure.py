"""A zone is the indexed circle around this pickup, scoped to its evaluation fleet."""

import os
from heapq import heapify, heappop

from .core import RADIUS, SURGE_RADIUS

SURGE_ENABLED = os.getenv("ENABLE_SURGE", "true").lower() in ("true", "1")
MIN_RUSH = max(1, int(os.getenv("SURGE_MIN_ORDERS", "2")))


def forecast(counts):
    """Predict READY arrivals in the next five minutes. Missing trailing bins are zero."""
    # One occupied bin, even if several empty intervals follow it, is
    # insufficient evidence for recommending a change in rider coverage.
    if len(counts) < 2 or max(counts) < 2:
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
    # Aggregate repeated pickups before the spherical check. The same pickup
    # can have many waiting orders and several completed history buckets.
    # Age -1 is live demand. Missing historical intervals are filled by forecast().
    rows = c.execute(
        """WITH boundary AS (
            SELECT date_bin('5 minutes',statement_timestamp(),timestamptz '2000-01-01 UTC') AS cut
        ), counts AS MATERIALIZED (
            SELECT -1 AS age, o.pickup_lat AS y, o.pickup_lng AS x, count(*) AS n
            FROM orders o JOIN dispatch_jobs j ON j.order_id=o.id
            WHERE j.fleet=%(fleet)s AND o.fleet=%(fleet)s AND o.status='READY' AND o.rider_id IS NULL
              AND NOT EXISTS (SELECT FROM offers f WHERE f.order_id=o.id
                              AND f.state='PENDING' AND f.expires_at>statement_timestamp())
              AND ll_to_earth(o.pickup_lat,o.pickup_lng)<@earth_box(ll_to_earth(%(y)s,%(x)s),%(r)s)
            GROUP BY o.pickup_lat,o.pickup_lng
            UNION ALL
            SELECT ceil(extract(epoch FROM cut-e.at)/300)::int-1 AS age,o.pickup_lat,o.pickup_lng,count(*)
            FROM boundary,events e JOIN orders o ON e.order_id=o.id
            WHERE e.event='READY' AND o.fleet=%(fleet)s AND e.at>=cut-interval '30 minutes' AND e.at<cut
            GROUP BY 1,2,3
        )
        SELECT age,sum(n)::bigint AS n FROM counts
        WHERE earth_distance(ll_to_earth(y,x),ll_to_earth(%(y)s,%(x)s))<=%(r)s
        GROUP BY age""",
        params,
    ).fetchall()
    counts = {row["age"]: row["n"] for row in rows}
    waiting = counts.pop(-1, 0)
    free = sum(r["free"] for r in candidates if r["metres"] <= RADIUS and not r.get("cooling", False))
    return pressure(waiting, free, forecast(counts))


def nearest_eligible(candidates, radius):
    """Nearest first. Only extract more riders if reservation races lose a slot."""
    queue = [
        (r["metres"], r["id"], r)
        for r in candidates
        if r["free"] > 0 and not r.get("cooling", False) and r["metres"] <= radius
    ]
    heapify(queue)
    while queue:
        yield heappop(queue)[2]


def nearby(c, params):
    # One cooldown set per order. Drop saturated riders before computing
    # exact distances or transferring rows. The GiST box is only a prefilter.
    return c.execute(
        """WITH available AS MATERIALIZED (
           SELECT a.id,a.capacity,l.lat,l.lng,
              a.capacity - (SELECT count(*) FROM offers f WHERE f.rider_id=a.id
                            AND f.state IN ('ACCEPTED','PENDING')) AS free
           FROM locations l JOIN actors a ON a.id=l.rider_id
           WHERE a.fleet=%(fleet)s AND l.seen>statement_timestamp()-interval '60 seconds'
             AND ll_to_earth(l.lat,l.lng) <@ earth_box(ll_to_earth(%(y)s,%(x)s),%(wide)s)
             AND a.id <> ALL (ARRAY(SELECT rider_id FROM offers WHERE order_id=%(id)s
                   AND state='EXPIRED' AND expires_at>now()-interval '60 seconds'))
        ), distances AS MATERIALIZED (
           SELECT *,earth_distance(ll_to_earth(lat,lng),ll_to_earth(%(y)s,%(x)s)) AS metres
           FROM available WHERE free>0
        )
        SELECT * FROM distances WHERE metres<=%(wide)s""",
        params,
    ).fetchall()
