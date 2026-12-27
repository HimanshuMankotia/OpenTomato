import math

from .core import SPEED, one, require
from .dispatch import wake_radius, wake_waiters
from .geo import dest, distance, pickup
from .limits import BUDGET_SQL, budget_args, check_budget
from .routing import HANDOFF, length, remaining, travel

PING_SQL = (
    "WITH budget AS ("
    + BUDGET_SQL
    + """), fix AS (
        INSERT INTO locations AS l(rider_id,lat,lng,seen,captured)
        SELECT %s,%s,%s,clock_timestamp(),coalesce(%s,clock_timestamp())
        FROM budget WHERE budget.retry_after=0 AND coalesce(%s::timestamptz,now()) BETWEEN now()-interval '60 seconds' AND now()+interval '10 seconds'
        ON CONFLICT(rider_id) DO UPDATE SET
        speed=CASE WHEN excluded.seen-l.seen BETWEEN interval '2 seconds' AND interval '60 seconds'
            THEN 0.65*coalesce(l.speed,%s)+0.35*least(14.0,
              earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(excluded.lat,excluded.lng))/
              extract(epoch from excluded.seen-l.seen))
            WHEN excluded.seen-l.seen>=interval '60 seconds' THEN NULL ELSE l.speed END,
        seen=excluded.seen,captured=excluded.captured,lat=excluded.lat,lng=excluded.lng
        WHERE excluded.captured>l.captured RETURNING seen,lat,lng),
        overdue AS MATERIALIZED (
            SELECT FROM dispatch_jobs WHERE fleet=%s
              AND due<=statement_timestamp()-interval '5 seconds' LIMIT 1)
        SELECT budget.retry_after, fix.seen,
          CASE WHEN fix.seen IS NULL THEN false
          WHEN NOT EXISTS (SELECT FROM overdue)
            AND NOT EXISTS (SELECT FROM dispatch_jobs WHERE fleet=%s AND waiting
                            AND due>statement_timestamp()+interval '1 second') THEN false
          WHEN NOT EXISTS (
              SELECT FROM slots s WHERE s.rider_id=%s
              AND NOT EXISTS (SELECT FROM offers f WHERE f.rider_id=s.rider_id AND f.slot=s.slot
                AND (f.state='ACCEPTED' OR
                  (f.state='PENDING' AND f.expires_at>clock_timestamp())))) THEN false
          WHEN EXISTS (SELECT FROM overdue) THEN true
          ELSE EXISTS (
              SELECT FROM dispatch_jobs j JOIN orders o ON o.id=j.order_id
              WHERE j.fleet=%s AND j.waiting AND j.due>statement_timestamp()+interval '1 second'
                AND o.status='READY' AND o.rider_id IS NULL
                AND ll_to_earth(o.pickup_lat,o.pickup_lng)<@earth_box(ll_to_earth(fix.lat,fix.lng),%s)
          ) END AS should_wake
        FROM budget LEFT JOIN fix ON true"""
)


def ping(c, u, p):
    args = (
        *budget_args("gps", u.id),
        u.id,
        p.lat,
        p.lng,
        p.captured_at,
        p.captured_at,
        SPEED,
        u.fleet,
        u.fleet,
        u.id,
        u.fleet,
        wake_radius(),
    )
    # Send BEGIN and the fix together. Keep the transaction open for any
    # repair so a failed publish still rolls back both the fix and its quota.
    with c.pipeline():
        result = c.execute(PING_SQL, args)
    row = result.fetchone()
    check_budget(row)
    if row["should_wake"]:
        # Expired reservations can trigger repair. Only the worker can actually reuse a slot.
        wake_waiters(c, u.fleet, rider_id=u.id)
    return {"updated": row["seen"] is not None, "last_seen": row["seen"]}


SNAPSHOT = """SELECT o.*,clock_timestamp() AS observed, l.lat AS y,l.lng AS x,l.seen,l.speed,
    l.seen>clock_timestamp()-interval '60 seconds' AS online,
    f.expires_at>clock_timestamp() AS pending,coalesce(f.surge,j.surge,false) AS surge,
    j.waiting,j.pressure, (SELECT jsonb_agg(jsonb_build_object('id',e.id,'event',e.event,'at',e.at) ORDER BY e.id)
        FROM events e WHERE e.order_id=o.id) AS timeline
    FROM orders o LEFT JOIN locations l ON l.rider_id=o.rider_id
    LEFT JOIN offers f ON f.order_id=o.id AND f.state IN ('PENDING','ACCEPTED')
    LEFT JOIN dispatch_jobs j ON j.order_id=o.id WHERE o.id=%s"""


def route_partner(c, oid):
    return one(
        c,
        """SELECT o.*,CASE WHEN a.batch_with=b.order_id THEN a.decision->'route' ELSE b.decision->'route' END AS plan
           FROM orders o JOIN offers a ON a.order_id=o.id
           JOIN offers b ON b.order_id=%s AND b.rider_id=a.rider_id
           WHERE a.state='ACCEPTED' AND b.state='ACCEPTED'
           AND ((a.batch_with=b.order_id AND a.decision->>'reason'='COMPATIBLE_BATCH')
             OR (b.batch_with=a.order_id AND b.decision->>'reason'='COMPATIBLE_BATCH'))""",
        oid,
    )


def snapshot(c, u, oid):
    o = one(c, SNAPSHOT, oid)
    require(o and u.owns(o), 404, "ORDER_NOT_FOUND", "Order not found.")
    partner = None
    if o["rider_id"] and o["status"] in ("READY", "PICKED_UP"):
        partner = route_partner(c, oid)
    return render(o, partner), o


def render(o, partner=None):
    """Render an authorized snapshot or the unassigned row returned by a write."""
    state = o["status"]
    dispatch = {"CANCELLED": "CANCELLED", "DELIVERED": "COMPLETED", "PICKED_UP": "IN_TRANSIT"}.get(
        state, "NOT_STARTED"
    )
    if state == "READY":
        dispatch = "ASSIGNED" if o["rider_id"] else "OFFERED" if o["pending"] else "SEARCHING"
    loc, eta, method, stop = None, None, None, None
    # Only the authorized explanation and support renderer use these fields.
    # Keep the established order and SSE response shapes unchanged.
    o["extra_seconds"] = None
    o["confirmed_route"] = None
    if o["rider_id"] and state in ("READY", "PICKED_UP"):
        # Only an accepted plan can influence the ETA. A proposed link may
        # have expired, or the other delivery may already have closed.
        o["confirmed_route"] = partner and partner["plan"]
        loc = dict(lat=o["y"], lng=o["x"], last_seen=o["seen"], online=bool(o["online"]))
        origin = pickup(o)
        stops, stop = remaining(o, partner, partner and partner["plan"])
        if loc["online"]:
            eta = math.ceil(travel(length([loc, *stops]), o["speed"]) + HANDOFF * len(stops))
            if stop:
                solo, _ = remaining(o, None, None)
                direct = math.ceil(travel(length([loc, *solo]), o["speed"]) + HANDOFF * len(solo))
                o["extra_seconds"] = max(0, eta - direct)
            method = "gps_smoothed" if o["speed"] else "distance_estimate"
    if state == "DELIVERED":
        eta = 0
    public = {
        key: o[key]
        for key in (
            "id",
            "status",
            "restaurant_id",
            "customer_id",
            "rider_id",
            "created_at",
            "updated_at",
            "surge",
            "timeline",
        )
    }
    public.update(
        total=float(o["total"]),
        pickup=origin if loc else pickup(o),
        delivery=dest(o),
        rider_location=loc,
        eta_seconds=eta,
        eta_method=method,
        dispatch_status=dispatch,
        payment_status="SUCCEEDED" if o["paid"] else "PENDING",
        batch=bool(stop),
        stop_number=stop,
    )
    return public


def explain(c, u, oid):
    view, o = snapshot(c, u, oid)
    offer = one(
        c,
        """SELECT distance_m,decision,created_at,state FROM offers
        WHERE order_id=%s ORDER BY created_at DESC LIMIT 1""",
        oid,
    )
    looking = view["dispatch_status"] == "SEARCHING"
    decision = (offer and offer["decision"]) or {}
    zone = o["pressure"] if looking else decision.get("zone")
    plan = o["confirmed_route"]
    metrics = None
    if plan:
        # A customer's ETA delta compares their own remaining trip from the
        # same fix. Never serialize the other order's deadline, legs or delay.
        metrics = dict(earlier_stop=view["stop_number"] == 2, extra_seconds=o["extra_seconds"])
        if u.role in ("admin", "rider"):
            metrics.update({k: plan[k] for k in ("separate_m", "combined_m", "saving_pct")})
            # Only project this order's recorded estimates. Older plans may
            # predate the stored minimum. Never infer past settings from env.
            timing = plan.get("timing", {}).get(str(oid))
            if timing and "required_slack_seconds" in plan:
                metrics["at_confirmation"] = {
                    key: timing[key]
                    for key in ("eta_seconds", "freshness_slack_seconds", "promise_slack_seconds")
                } | {"required_slack_seconds": plan["required_slack_seconds"]}
    events = {e["event"]: e["at"] for e in view["timeline"]}

    def elapsed(start, end):
        from datetime import datetime

        if start in events and end in events:
            return round(
                (
                    datetime.fromisoformat(events[end]) - datetime.fromisoformat(events[start])
                ).total_seconds(),
                3,
            )

    if looking or not offer:
        reason = view["dispatch_status"]
    elif plan:
        reason = "COMPATIBLE_BATCH"
    elif offer["state"] == "PENDING":
        reason = "OFFERED"
    elif decision.get("route"):
        reason = "BATCH_ENDED"
    else:
        reason = decision.get("reason", offer["state"])
    return dict(
        decision=reason,
        zone=zone,
        route=metrics,
        distance_m=offer["distance_m"] if offer and not looking else None,
        free_before=decision.get("free_before") if not looking else None,
        phases_seconds=dict(
            kitchen=elapsed("ACCEPTED", "READY"),
            assignment=elapsed("READY", "RIDER_ASSIGNED"),
            pickup=elapsed("RIDER_ASSIGNED", "PICKED_UP"),
            delivery=elapsed("PICKED_UP", "DELIVERED"),
        ),
    )


def classify(s, o):
    status = o["status"]
    age = (o["observed"] - o["updated_at"]).total_seconds()
    if status in ("DELIVERED", "CANCELLED"):
        return "NONE"
    if not o["paid"]:
        return "PAYMENT_PENDING"
    if status == "ACCEPTED" and age > o["prep_minutes"] * 60:
        return "RESTAURANT_DELAY"
    if o["rider_id"] and not o["online"]:
        return "RIDER_OFFLINE"
    if s["dispatch_status"] == "SEARCHING":
        if any(e["event"] == "OFFER_EXPIRED" for e in s["timeline"]):
            return "OFFER_TIMEOUT"
        if o["waiting"]:
            return "RIDER_SHORTAGE"
    if (
        status == "READY"
        and o["assigned_at"]
        and (o["observed"] - o["assigned_at"]).total_seconds() > 600
    ):
        return "PICKUP_DELAY"
    if status == "PICKED_UP" and age > distance(pickup(o), o) * 1.25 / SPEED + 600:
        return "DELIVERY_DELAY"
    return "UNKNOWN"
