import math

from .core import SPEED, one, require
from .dispatch import wake_waiters
from .geo import dest, distance, pickup


def ping(c, u, p):
    # Serialize just this rider's fixes, not position writes across the fleet.
    row = one(
        c,
        """INSERT INTO locations AS l(rider_id,lat,lng,seen,captured)
        SELECT %s,%s,%s,clock_timestamp(),coalesce(%s,clock_timestamp())
        WHERE coalesce(%s::timestamptz,now()) BETWEEN now()-interval '60 seconds' AND now()+interval '10 seconds'
        ON CONFLICT(rider_id) DO UPDATE SET
        speed=CASE WHEN excluded.seen-l.seen BETWEEN interval '2 seconds' AND interval '60 seconds'
            THEN 0.65*coalesce(l.speed,%s)+0.35*least(14.0,
              earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(excluded.lat,excluded.lng))/
              extract(epoch from excluded.seen-l.seen))
            WHEN excluded.seen-l.seen>=interval '60 seconds' THEN NULL ELSE l.speed END,
        seen=excluded.seen,captured=excluded.captured,lat=excluded.lat,lng=excluded.lng
        WHERE excluded.captured>l.captured RETURNING seen,
          EXISTS (SELECT FROM slots s WHERE s.rider_id=l.rider_id
            AND NOT EXISTS (SELECT FROM offers f WHERE f.rider_id=s.rider_id AND f.slot=s.slot
              AND (f.state='ACCEPTED' OR
                (f.state='PENDING' AND f.expires_at>clock_timestamp())))) AS has_space""",
        u.id,
        p.lat,
        p.lng,
        p.captured_at,
        p.captured_at,
        SPEED,
    )
    if row and row["has_space"]:
        # Expired reservations can trigger repair. Only the worker can actually reuse a slot.
        wake_waiters(c, u.fleet)
    return {"updated": bool(row), "last_seen": row["seen"] if row else None}


SNAPSHOT = """SELECT o.*,clock_timestamp() AS observed, l.lat AS y,l.lng AS x,l.seen,l.speed,
    l.seen>clock_timestamp()-interval '60 seconds' AS online,
    f.expires_at>clock_timestamp() AS pending,coalesce(f.surge,j.surge,false) AS surge,
    j.waiting, (SELECT jsonb_agg(jsonb_build_object('id',e.id,'event',e.event,'at',e.at) ORDER BY e.id)
        FROM events e WHERE e.order_id=o.id) AS timeline
    FROM orders o LEFT JOIN locations l ON l.rider_id=o.rider_id
    LEFT JOIN offers f ON f.order_id=o.id AND f.state IN ('PENDING','ACCEPTED')
    LEFT JOIN dispatch_jobs j ON j.order_id=o.id WHERE o.id=%s"""


def snapshot(c, u, oid):
    o = one(c, SNAPSHOT, oid)
    require(o and u.owns(o), 404, "ORDER_NOT_FOUND", "Order not found.")
    state = o["status"]
    dispatch = {"CANCELLED": "CANCELLED", "DELIVERED": "COMPLETED", "PICKED_UP": "IN_TRANSIT"}.get(
        state, "NOT_STARTED"
    )
    if state == "READY":
        dispatch = "ASSIGNED" if o["rider_id"] else "OFFERED" if o["pending"] else "SEARCHING"
    loc, eta, method, stop = None, None, None, None
    if o["rider_id"] and state in ("READY", "PICKED_UP"):
        partner = one(
            c,
            """SELECT o.* FROM orders o JOIN offers a ON a.order_id=o.id
           JOIN offers b ON b.order_id=%s AND b.rider_id=a.rider_id WHERE a.state='ACCEPTED' AND b.state='ACCEPTED'
           AND ((a.batch_with=b.order_id AND b.created_at<=a.created_at)
             OR (b.batch_with=a.order_id AND a.created_at<=b.created_at))""",
            oid,
        )
        loc = dict(lat=o["y"], lng=o["x"], last_seen=o["seen"], online=bool(o["online"]))
        origin = pickup(o)
        if partner:
            stop = (
                1
                if (distance(origin, o), str(oid)) < (distance(origin, partner), str(partner["id"]))
                else 2
            )
        if loc["online"]:
            via = state == "READY"
            route = [loc] + ([origin] if via else []) + ([partner] if stop == 2 else []) + [o]
            metres = sum(distance(a, b) for a, b in zip(route, route[1:]))
            eta = math.ceil(metres * 1.25 / max(2, o["speed"] or SPEED) + 60 * (1 + via + (stop == 2)))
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
    return public, o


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
