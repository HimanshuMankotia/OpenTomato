"""Dispatch runs only in a queue consumer. Every assignment writer locks the order first."""

import time

from .core import HOSTED, RADIUS, SURGE_RADIUS, db, event, one, require
from .geo import batch_plan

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


def enqueue(c, o):
    job = one(
        c,
        "INSERT INTO dispatch_jobs(order_id,fleet) VALUES(%s,%s) RETURNING due",
        o["id"],
        o["fleet"],
    )
    publish(o["id"], job["due"])


def wake_waiters(c, fleet, count=2):
    # Repair lost callbacks first. A grace period leaves normal deliveries alone.
    # Only searches without a pending offer can move ahead of their deadline.
    rows = c.execute(
        """WITH next AS (SELECT order_id FROM dispatch_jobs
        WHERE fleet=%s AND (due<=statement_timestamp()-interval '5 seconds'
          OR (waiting AND due>statement_timestamp()+interval '1 second'))
        ORDER BY CASE WHEN due<=statement_timestamp() THEN due END, created_at
        LIMIT %s FOR UPDATE SKIP LOCKED)
        UPDATE dispatch_jobs j SET due=clock_timestamp(), misses=0 FROM next
        WHERE j.order_id=next.order_id RETURNING j.order_id""",
        (fleet, count),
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
        wake_waiters(c, o["fleet"], 1)


def accept(c, uid, offer_id):
    ref = one(c, "SELECT order_id FROM offers WHERE id=%s AND rider_id=%s", offer_id, uid)
    require(ref, 404, "OFFER_NOT_FOUND", "No such offer for this rider.")
    oid = ref["order_id"]
    o = one(c, "SELECT * FROM orders WHERE id=%s FOR UPDATE", oid)
    f = one(c, "SELECT * FROM offers WHERE id=%s FOR UPDATE", offer_id)
    if f["state"] == "ACCEPTED" and o["rider_id"] == uid:
        return oid
    require(
        f["state"] == "PENDING" and o["status"] == "READY" and not o["rider_id"],
        409,
        "OFFER_EXPIRED",
        "This offer is no longer available.",
    )
    assigned = one(
        c,
        """UPDATE offers SET state='ACCEPTED' WHERE id=%s
        AND expires_at>clock_timestamp() AND state='PENDING'
        AND EXISTS(SELECT 1 FROM locations WHERE rider_id=%s AND seen>clock_timestamp()-interval '60 seconds')
        RETURNING id""",
        offer_id,
        uid,
    )
    require(
        assigned,
        409,
        "OFFER_EXPIRED",
        "Offer expired or rider offline. Send a fresh GPS fix and check offers.",
    )
    c.execute(
        "INSERT INTO assignments(order_id,offer_id,rider_id) VALUES(%s,%s,%s)", (oid, offer_id, uid)
    )
    c.execute("UPDATE orders SET rider_id=%s,assigned_at=clock_timestamp() WHERE id=%s", (uid, oid))
    c.execute("DELETE FROM dispatch_jobs WHERE order_id=%s", (oid,))
    event(c, oid, "RIDER_ASSIGNED")
    return oid


def choose(c, o):
    params = dict(
        y=o["pickup_lat"], x=o["pickup_lng"], id=o["id"], fleet=o["fleet"], r=RADIUS, wide=SURGE_RADIUS
    )
    # The bounding cube uses the GiST index. The spherical distance removes corner false positives.
    candidates = c.execute(
        """
        SELECT a.id,a.capacity,earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%(y)s,%(x)s)) AS metres,
        a.capacity-(SELECT count(*) FROM offers f WHERE f.rider_id=a.id
            AND state IN ('ACCEPTED','PENDING')) AS free,
        EXISTS(SELECT 1 FROM offers WHERE order_id=%(id)s AND rider_id=a.id
            AND expires_at>now()-interval '60 seconds' AND state='EXPIRED') AS cooling
        FROM locations l JOIN actors a ON a.id=l.rider_id
        WHERE a.fleet=%(fleet)s AND l.seen>statement_timestamp()-interval '60 seconds'
          AND ll_to_earth(l.lat,l.lng) <@ earth_box(ll_to_earth(%(y)s,%(x)s),%(wide)s)
          AND earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%(y)s,%(x)s))<=%(wide)s
        ORDER BY metres,a.id""",
        params,
    ).fetchall()
    demand = one(
        c,
        """SELECT count(*) AS n FROM orders o JOIN dispatch_jobs j ON j.order_id=o.id
        WHERE o.status='READY' AND o.rider_id IS NULL AND o.fleet=%s AND (j.waiting OR j.due<=now())
        AND ll_to_earth(o.pickup_lat,o.pickup_lng)<@earth_box(ll_to_earth(%s,%s),%s)
        AND earth_distance(ll_to_earth(o.pickup_lat,o.pickup_lng),ll_to_earth(%s,%s))<=%s""",
        o["fleet"],
        params["y"],
        params["x"],
        RADIUS,
        params["y"],
        params["x"],
        RADIUS,
    )["n"]
    supply = sum(r["free"] for r in candidates if r["metres"] <= RADIUS)
    surge = demand > max(1, supply)
    for r in candidates:
        if r["metres"] > RADIUS and not surge:
            break
        if r["cooling"] or not r["free"]:
            continue
        uid = r["id"]
        # Serialize capacity decisions without competing with the GPS upsert.
        if not one(c, "SELECT id FROM actors WHERE id=%s FOR NO KEY UPDATE SKIP LOCKED", uid):
            continue
        slot = one(
            c,
            """SELECT s.slot FROM slots s JOIN locations l USING(rider_id)
            WHERE s.rider_id=%s AND l.seen>clock_timestamp()-interval '60 seconds'
            AND earth_distance(ll_to_earth(l.lat,l.lng),ll_to_earth(%s,%s))<=%s
            AND NOT EXISTS (SELECT FROM offers f WHERE f.rider_id=s.rider_id AND f.slot=s.slot
                AND state IN ('PENDING','ACCEPTED')) ORDER BY slot LIMIT 1""",
            uid,
            params["y"],
            params["x"],
            SURGE_RADIUS if surge else RADIUS,
        )
        if not slot:
            continue
        active = c.execute(
            """SELECT o.* FROM offers f JOIN orders o ON o.id=f.order_id
             WHERE f.rider_id=%s AND f.state IN ('PENDING','ACCEPTED')""",
            (uid,),
        ).fetchall()
        # A route plan is optional. The locked, free slot determines capacity.
        partner = None
        if r["capacity"] == 2 and active and batch_plan(active[0], o):
            partner = active[0]["id"]
        offer = one(
            c,
            """INSERT INTO offers(order_id,rider_id,slot,distance_m,surge,batch_with)
            VALUES(%s,%s,%s,%s,%s,%s) RETURNING expires_at""",
            o["id"],
            uid,
            slot["slot"],
            round(r["metres"]),
            surge,
            partner,
        )
        return offer["expires_at"], surge
    return None, surge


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
        expired = one(
            c,
            """UPDATE offers SET state='EXPIRED' WHERE order_id=%s AND state='PENDING'
            AND expires_at<=clock_timestamp() RETURNING id""",
            oid,
        )
        if expired:
            event(c, oid, "OFFER_EXPIRED")
        expires_at, surge = choose(c, o)
        found = expires_at is not None
        if found:
            event(c, oid, "OFFER_SENT")
            delay = 30
        else:
            delay = min(2 ** min(5, job["misses"]), 30)
        parked = not found and job["misses"] >= 12
        schedule = one(
            c,
            """UPDATE dispatch_jobs SET waiting=%s,misses=%s,surge=%s,
            due=CASE WHEN %s THEN 'infinity'::timestamptz
                     ELSE coalesce(%s::timestamptz,clock_timestamp()+make_interval(secs=>%s)) END
            WHERE order_id=%s RETURNING CASE WHEN isfinite(due) THEN due END AS due""",
            not found,
            0 if found else job["misses"] + 1,
            surge,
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
