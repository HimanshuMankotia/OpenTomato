"""Dispatch runs only in a queue consumer. Every assignment writer locks the order first."""

import time

from psycopg.types.json import Jsonb

from . import pressure
from .core import HOSTED, RADIUS, SURGE_RADIUS, db, one, require, standalone
from .limits import BUDGET_SQL, budget_args, check_budget
from .pressure import measure, nearby, nearest_eligible
from .routing import evaluate

TOPIC = "opentomato-dispatch"


def publish(oid, due=None, delay=0):
    # The order is already locked. An early consumer waits for the enqueue transaction.
    # Failure to publish aborts that transaction so a READY state can't lose its wakeup.
    if HOSTED:
        from vercel.queue.sync import send

        payload = {"order_id": str(oid)}
        if due is not None:
            payload["due"] = due.isoformat()
        send(TOPIC, payload, delay=delay or None)


POLL_SQL = (
    "WITH budget AS ("
    + BUDGET_SQL
    + """)
    SELECT retry_after, CASE WHEN retry_after=0 THEN (
        SELECT jsonb_agg(jsonb_build_object('offer_id',f.id,'order_id',f.order_id)
                         ORDER BY f.expires_at,f.id)
        FROM offers f JOIN locations l USING(rider_id)
        WHERE f.rider_id=%s AND f.state='PENDING'
          AND f.expires_at>clock_timestamp() AND l.seen>clock_timestamp()-interval '60 seconds'
    ) END AS offers FROM budget"""
)


def poll(uid):
    # Skip both the read and the payload work when the quota is exhausted.
    row = standalone(POLL_SQL, *budget_args("offers", uid), uid)
    check_budget(row)
    return row["offers"] or []


def wake_radius():
    # Pressure can change while a job is parked. The worker recomputes
    # actual eligibility, including the current surge threshold.
    return max(RADIUS, SURGE_RADIUS) if pressure.SURGE_ENABLED else RADIUS


def wake_waiters(c, fleet, count=2, *, rider_id=None):
    # Repair lost callbacks first. A grace period leaves normal deliveries alone.
    # Only searches without a pending offer can move ahead of their deadline.
    # Explicit fleet repairs may omit the rider. Capacity signals always use
    # the fresh fix, including the one just written by the GPS transaction.
    rows = c.execute(
        """WITH origin AS MATERIALIZED (
            SELECT ll_to_earth(lat,lng) AS point FROM locations
            WHERE rider_id=%(rider)s AND seen>statement_timestamp()-interval '60 seconds'
        ), overdue AS MATERIALIZED (
            SELECT order_id FROM dispatch_jobs WHERE fleet=%(fleet)s
              AND due<=statement_timestamp()-interval '5 seconds'
            ORDER BY due, created_at LIMIT %(count)s FOR UPDATE SKIP LOCKED
        ), parked AS (
            SELECT j.order_id FROM dispatch_jobs j JOIN orders o ON o.id=j.order_id
            WHERE j.fleet=%(fleet)s AND j.waiting AND o.status='READY' AND o.rider_id IS NULL
              AND j.due>statement_timestamp()+interval '1 second'
              AND (%(rider)s::uuid IS NULL OR (
                ll_to_earth(o.pickup_lat,o.pickup_lng)<@earth_box((SELECT point FROM origin),%(radius)s)
                AND earth_distance(ll_to_earth(o.pickup_lat,o.pickup_lng),
                                   (SELECT point FROM origin))<=%(radius)s))
            ORDER BY j.created_at LIMIT (%(count)s-(SELECT count(*) FROM overdue))
            FOR UPDATE OF j SKIP LOCKED
        ), selected AS (
            SELECT order_id FROM overdue UNION ALL SELECT order_id FROM parked
        )
        UPDATE dispatch_jobs j SET due=clock_timestamp(), misses=0 FROM selected
        WHERE j.order_id=selected.order_id RETURNING j.order_id""",
        dict(fleet=fleet, count=count, rider=rider_id, radius=wake_radius()),
    ).fetchall()
    for row in rows:
        # A repair is an immediate nudge to check for due work. A backed-up
        # broker may deliver it after another ping has nudged the same job.
        publish(row["order_id"])


def release(c, o):
    c.execute("DELETE FROM dispatch_jobs WHERE order_id=%s", (o["id"],))
    freed = one(
        c,
        """UPDATE offers SET state=CASE WHEN state='ACCEPTED' THEN 'CLOSED' ELSE 'REVOKED' END
        WHERE order_id=%s AND state IN ('PENDING','ACCEPTED') RETURNING rider_id""",
        o["id"],
    )
    if freed:
        wake_waiters(c, o["fleet"], 1, rider_id=freed["rider_id"])


def evaluate_live(c, first, second, rider):
    # One database clock for both meals. Never restart a budget on retries,
    # worker redeployment, assignment, or acceptance by the second rider tap.
    rows = c.execute(
        """SELECT order_id,
            extract(epoch FROM statement_timestamp() - (min(at) FILTER (WHERE event='READY'))) AS ready_age_seconds,
            extract(epoch FROM statement_timestamp() - (min(at) FILTER (WHERE event='PLACED'))) AS placed_age_seconds
        FROM events WHERE order_id IN (%s, %s) AND event IN ('PLACED','READY') GROUP BY order_id""",
        (first["id"], second["id"]),
    ).fetchall()
    ages = {row["order_id"]: row for row in rows}

    def timed(order):
        row = ages.get(order["id"], {})
        return order | {
            key: float(row[key]) if row.get(key) is not None else None
            for key in ("ready_age_seconds", "placed_age_seconds")
        }

    return evaluate(timed(first), timed(second), rider)


def accept(c, uid, offer_id):
    # Resolve ownership and lock the order first. Re-read the offer after
    # acquiring the lock so a concurrent acceptance or expiry is visible.
    o = one(
        c,
        """SELECT o.* FROM orders o JOIN offers f ON f.order_id=o.id
        WHERE f.id=%s AND f.rider_id=%s FOR UPDATE OF o""",
        offer_id,
        uid,
    )
    require(o, 404, "OFFER_NOT_FOUND", "No such offer for this rider.")
    oid = o["id"]
    f = one(c, "SELECT * FROM offers WHERE id=%s FOR UPDATE", offer_id)
    if f["state"] == "ACCEPTED" and o["rider_id"] == uid:
        return oid
    # Delivery closes a winning offer and releases its slot. Cancellation can
    # also close an offer, so only replay a completed, recorded assignment.
    if f["state"] == "CLOSED" and o["status"] == "DELIVERED" and o["rider_id"] == uid:
        if one(
            c,
            "SELECT 1 FROM assignments WHERE order_id=%s AND offer_id=%s AND rider_id=%s",
            oid,
            offer_id,
            uid,
        ):
            return oid
    require(
        f["state"] == "PENDING" and o["status"] == "READY" and not o["rider_id"],
        409,
        "OFFER_EXPIRED",
        "This offer is no longer available.",
    )
    # Serialize acceptances on this rider. Do not wait on another order
    # while holding our order lock. If pickup or cancellation owns that row,
    # keep this assignment independent.
    actor = one(
        c,
        "SELECT capacity FROM actors WHERE id=%s FOR NO KEY UPDATE",
        uid,
    )
    partner, plan, reason = None, None, "SINGLE"
    if actor["capacity"] == 2:
        other = one(
            c,
            """SELECT o.*, l.lat AS rider_lat,l.lng AS rider_lng,l.speed AS rider_speed
            FROM orders o JOIN offers f ON f.order_id=o.id JOIN locations l ON l.rider_id=f.rider_id
            WHERE f.rider_id=%s AND f.state='ACCEPTED' FOR SHARE OF o SKIP LOCKED""",
            uid,
        )
        if other:
            fix = dict(lat=other["rider_lat"], lng=other["rider_lng"], speed=other["rider_speed"])
            plan, reason = evaluate_live(c, other, o, fix)
            if plan:
                partner = other["id"]
    decision = (f["decision"] or {}) | dict(route=plan, reason=reason)
    # Every dependent write is sourced from the guarded UPDATE. A lost race,
    # expired offer or stale GPS produces zero rows throughout this statement.
    assigned = one(
        c,
        """WITH won AS (
            UPDATE offers SET state='ACCEPTED',batch_with=%s,decision=%s
            WHERE id=%s AND state='PENDING' AND expires_at>clock_timestamp()
              AND EXISTS (SELECT FROM locations WHERE rider_id=%s
                          AND seen>clock_timestamp()-interval '60 seconds')
            RETURNING id,order_id,rider_id
        ), claim AS (
            INSERT INTO assignments(order_id,offer_id,rider_id)
            SELECT order_id,id,rider_id FROM won RETURNING order_id,rider_id
        ), assigned AS (
            UPDATE orders o SET rider_id=a.rider_id, assigned_at=clock_timestamp()
            FROM claim a WHERE o.id=a.order_id
        ), finished AS (
            DELETE FROM dispatch_jobs j USING claim a WHERE a.order_id=j.order_id
        )
        INSERT INTO events(order_id,event) SELECT order_id,'RIDER_ASSIGNED' FROM claim
        RETURNING order_id""",
        partner,
        Jsonb(decision),
        offer_id,
        uid,
    )
    require(
        assigned,
        409,
        "OFFER_EXPIRED",
        "Offer expired or rider offline. Send a fresh GPS fix and check offers.",
    )
    return oid


def choose(c, o):
    params = dict(
        y=o["pickup_lat"], x=o["pickup_lng"], id=o["id"], fleet=o["fleet"], r=RADIUS, wide=SURGE_RADIUS
    )
    candidates = nearby(c, params)
    zone = measure(c, params, candidates)
    surge = zone["expanded"]
    for r in nearest_eligible(candidates, zone["radius_m"]):
        uid = r["id"]
        # Serialize capacity decisions without competing with the GPS upsert.
        if not one(c, "SELECT id FROM actors WHERE id=%s FOR NO KEY UPDATE SKIP LOCKED", uid):
            continue
        slot = one(
            c,
            """SELECT s.slot,l.lat,l.lng,l.speed,count(*) OVER () AS free_before,
            earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%s,%s)) AS metres FROM slots s JOIN locations l USING(rider_id)
            WHERE s.rider_id=%s AND l.seen>clock_timestamp()-interval '60 seconds'
            AND earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%s,%s))<=%s
            AND NOT EXISTS (SELECT FROM offers f WHERE f.rider_id=s.rider_id AND f.slot=s.slot
                AND state IN ('PENDING','ACCEPTED')) ORDER BY slot LIMIT 1""",
            params["y"],
            params["x"],
            uid,
            params["y"],
            params["x"],
            SURGE_RADIUS if surge else RADIUS,
        )
        if not slot:
            continue
        partner, plan = None, None
        reason = "SINGLE" if slot["free_before"] == r["capacity"] else "INDEPENDENT"
        if r["capacity"] == 2 and slot["free_before"] == 1:
            # The batch_with foreign key takes a lock on the other order.
            # Never wait for it while holding the rider lock: an acceptance
            # can own that order and be waiting for this very rider.
            other = one(
                c,
                """SELECT o.* FROM offers f JOIN orders o ON o.id=f.order_id
                WHERE f.rider_id=%s AND (f.state='ACCEPTED' OR
                  (f.state='PENDING' AND f.expires_at>clock_timestamp()))
                FOR SHARE OF o SKIP LOCKED""",
                uid,
            )
            if other:
                plan, reason = evaluate_live(c, other, o, slot)
                if plan:
                    partner = other["id"]
            else:
                reason = "PARTNER_UNAVAILABLE"
        # An offer can suggest a route. Only acceptance can establish a link.
        decision = dict(
            zone=zone, free_before=slot["free_before"], proposed=plan, proposal_reason=reason
        )
        offer = one(
            c,
            """WITH reserved AS (
                INSERT INTO offers(order_id,rider_id,slot,distance_m,surge,decision,batch_with)
                VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING expires_at,order_id
            ), logged AS (
                INSERT INTO events(order_id,event) SELECT order_id,'OFFER_SENT' FROM reserved
            ) SELECT expires_at FROM reserved""",
            o["id"],
            uid,
            slot["slot"],
            round(slot["metres"]),
            surge,
            Jsonb(decision),
            partner,
        )
        return offer["expires_at"], zone
    return None, zone


def process(oid=None, *, expected_due=None):
    with db() as c:
        if oid:
            o = one(c, "SELECT * FROM orders WHERE id=%s FOR UPDATE", oid)
        else:
            o = one(
                c,
                """SELECT o.* FROM dispatch_jobs j JOIN orders o ON j.order_id=o.id
                WHERE j.due<=now() ORDER BY j.due,j.created_at LIMIT 1 FOR UPDATE OF o SKIP LOCKED""",
            )
        if not o:
            return False
        oid = o["id"]
        job = one(
            c,
            """SELECT misses, due=%s::timestamptz AS current_callback,
                      ceil(extract(epoch FROM due-clock_timestamp()))::int AS seconds_left
            FROM dispatch_jobs WHERE order_id=%s AND isfinite(due)
            FOR UPDATE""",
            expected_due,
            oid,
        )
        if not job or o["status"] != "READY" or o["rider_id"]:
            return False
        if job["current_callback"] is False:
            # A tagged delivery from an older schedule cannot claim a replacement.
            # SQL NULL denotes a repair, legacy message or local worker.
            return False
        if job["seconds_left"] > 0:
            if job["current_callback"]:
                # Only the callback for this exact deadline can request redelivery.
                from vercel.queue.sync import RetryAfter

                raise RetryAfter(job["seconds_left"])
            return False
        c.execute(
            """WITH expired AS (
                UPDATE offers SET state='EXPIRED' WHERE order_id=%s AND state='PENDING'
                AND expires_at<=clock_timestamp() RETURNING order_id
            ) INSERT INTO events(order_id,event) SELECT order_id,'OFFER_EXPIRED' FROM expired""",
            (oid,),
        )
        expires_at, zone = choose(c, o)
        found = expires_at is not None
        delay = 30 if found else min(2 ** min(5, job["misses"]), 30)
        parked = not found and job["misses"] >= 12
        schedule = one(
            c,
            """UPDATE dispatch_jobs SET waiting=%s,misses=%s,surge=%s,pressure=%s,
            due=CASE WHEN %s THEN 'infinity'::timestamptz
                     ELSE coalesce(%s::timestamptz,clock_timestamp()+make_interval(secs=>%s)) END
            WHERE order_id=%s RETURNING CASE WHEN isfinite(due) THEN due END AS due""",
            not found,
            0 if found else job["misses"] + 1,
            zone["expanded"],
            Jsonb(zone),
            parked,
            expires_at,
            delay,
            oid,
        )
        if not parked:
            publish(oid, schedule["due"], delay)
        return True


def run():
    import logging

    while True:
        try:
            if not process():
                time.sleep(0.12)
        except Exception:
            logging.exception("Dispatch rolled back")
            time.sleep(1)


if __name__ == "__main__":
    run()
