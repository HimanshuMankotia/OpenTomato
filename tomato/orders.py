import hashlib
import hmac
import json
import os
import re
import time
from uuid import uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from . import dispatch
from .core import Error, one, require, standalone, token
from .geo import require_pickup
from .limits import BUDGET_SQL, budget_args, check_budget
from .models import Payment


def actors(c, body):
    fleet = uuid4()
    out = {}
    for role, count in (
        ("customer", body.customers),
        ("restaurant", body.restaurants),
        ("rider", body.riders),
    ):
        ids = [uuid4() for _ in range(count)]
        cap = body.rider_capacity if role == "rider" else None
        c.execute(
            """INSERT INTO actors(id,fleet,role,capacity,lat,lng)
            SELECT unnest(%s::uuid[]),%s,%s,%s,%s,%s""",
            (ids, fleet, role, cap, body.near.lat, body.near.lng),
        )
        if cap:
            c.execute(
                "INSERT INTO slots SELECT i,n FROM unnest(%s::uuid[]) i CROSS JOIN generate_series(1,%s) n",
                (ids, cap),
            )
        out[role + "s"] = [
            dict(id=uid, token=token(uid, role, fleet), **({"capacity": cap} if cap else {}))
            for uid in ids
        ]
    return out


def create(u, b, key):
    if u.browser:
        from .core import db
        from .market import check_cart

        u.check("customer")
        with db() as c:
            check_cart(c, u, b, key)
            return insert_order(u, b, key, lambda sql, *args: one(c, sql, *args))
    return insert_order(u, b, key, standalone)


def insert_order(u, b, key, query):
    correct_customer = b.customer_id in (None, u.id)
    payload = b.model_dump(mode="json")
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    # Use one statement for the pickup lookup, insertion and initial event.
    # ON CONFLICT can see an uncommitted rival invisible to this statement's
    # snapshot. A losing writer reads the committed fingerprint separately.
    row = query(
        "WITH budget AS ("
        + BUDGET_SQL
        + """), shop AS MATERIALIZED (
            SELECT s.id,s.lat,s.lng,customer.id AS customer_id,
                   coalesce(%s,customer.lat) AS dest_lat,coalesce(%s,customer.lng) AS dest_lng
            FROM actors s CROSS JOIN actors customer
            WHERE customer.id=%s AND s.id=%s AND s.role='restaurant' AND s.fleet=%s
              AND %s AND EXISTS (SELECT 1 FROM budget WHERE retry_after=0)
        ), created AS (
            INSERT INTO orders(fleet,customer_id,restaurant_id,idempotency_key,fingerprint,
                total,items,pickup_lat,pickup_lng,lat,lng,prep_minutes)
            SELECT %s,customer_id,id,%s,%s,%s,%s,lat,lng,dest_lat,dest_lng,%s
            FROM shop WHERE lat IS NOT NULL AND lng IS NOT NULL
              AND dest_lat IS NOT NULL AND dest_lng IS NOT NULL
            ON CONFLICT(customer_id,idempotency_key) DO NOTHING RETURNING *
        ), logged AS (
            INSERT INTO events(order_id,event) SELECT id,'PLACED' FROM created RETURNING id,event,at
        )
        SELECT o.*,budget.retry_after,shop.id IS NOT NULL AS found,
            shop.lat AS shop_lat,shop.lng AS shop_lng,
            shop.dest_lat IS NOT NULL AND shop.dest_lng IS NOT NULL AS has_delivery,
            false AS surge,jsonb_build_array(to_jsonb(e)) AS timeline
        FROM budget LEFT JOIN shop ON true LEFT JOIN created o ON true LEFT JOIN logged e ON true""",
        *budget_args("order", u.id),
        b.delivery.lat if b.delivery else None,
        b.delivery.lng if b.delivery else None,
        u.id,
        b.restaurant_id,
        u.fleet,
        u.role == "customer" and correct_customer,
        u.fleet,
        key,
        fingerprint,
        b.total,
        Jsonb(payload["items"]),
        b.prep_minutes,
    )
    check_budget(row)
    u.check("customer")
    require(correct_customer, 403, "FORBIDDEN", "Cannot order for another customer.")
    require(row["found"], 404, "RESTAURANT_NOT_FOUND", "Restaurant not found in this fleet.")
    if row["id"] is not None:
        return row, True
    orig = query(
        "SELECT id,fingerprint FROM orders WHERE customer_id=%s AND idempotency_key=%s", u.id, key
    )
    # A replay uses the original immutable pins even if the actor profile changed.
    if not orig:
        require_pickup(row["shop_lat"], row["shop_lng"])
        require(row["has_delivery"], 422, "DELIVERY_REQUIRED", "Choose a delivery location.")
        raise Error(503, "UNAVAILABLE", "Retry checkout with the same key.")
    require(
        orig["fingerprint"] == fingerprint,
        409,
        "IDEMPOTENCY_CONFLICT",
        "Key already used with different order data.",
    )
    return orig, False


def transition(c, u, oid, status):
    # Send BEGIN with the lock. The following statement gets a new snapshot
    # so it includes events committed while waiting for this order.
    with c.pipeline():
        locked = c.execute(
            """SELECT id,fleet,customer_id,restaurant_id,rider_id,status,paid,
                      clock_timestamp() AS locked_at
               FROM orders WHERE id=%s FOR UPDATE""",
            (oid,),
        )
    o = locked.fetchone()
    require(o and u.owns(o), 404, "ORDER_NOT_FOUND", "Order not found.")
    before = o["status"]
    if status == "CANCELLED":
        cancel = {
            "PLACED": ("customer", "admin"),
            "ACCEPTED": ("restaurant", "admin"),
            "READY": ("admin",),
        }
        require(before in cancel, 409, "INVALID_TRANSITION", "Cancellation is closed.")
        u.check(*cancel[before])
        dispatch.release(c, o)
    else:
        previous = {
            "ACCEPTED": "PLACED",
            "READY": "ACCEPTED",
            "PICKED_UP": "READY",
            "DELIVERED": "PICKED_UP",
        }
        u.check("restaurant" if status in ("ACCEPTED", "READY") else "rider")
        require(
            previous[status] == before,
            409,
            "INVALID_TRANSITION",
            f"Cannot move from {before} to {status}.",
        )
        require(o["paid"], 409, "PAYMENT_REQUIRED", "Verify payment before accepting the order.")
        if status in ("ACCEPTED", "READY"):
            due = o["locked_at"] if status == "READY" else None
            return kitchen_change(c, oid, status, due)
        if status == "DELIVERED":
            dispatch.release(c, o)
    c.execute(
        """WITH changed AS (
           UPDATE orders SET status=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING id,status
        ) INSERT INTO events(order_id,event) SELECT id,status FROM changed""",
        (status, oid),
    )


KITCHEN_EVENTS = """, logged AS (
            INSERT INTO events(order_id,event) SELECT id,status FROM changed RETURNING id,event,at
        )"""
KITCHEN_VIEW = """o.*,false AS surge,false AS pending,
            (SELECT jsonb_agg(to_jsonb(history) ORDER BY history.id)
             FROM (SELECT id,event,at FROM events WHERE order_id=o.id
                   UNION ALL SELECT id,event,at FROM logged) history) AS timeline"""


def ready_if_accepted(c, u, oid):
    """Lock by updating the paid, accepted order and enqueue before committing."""
    # If ACCEPTED is still in flight this snapshot can miss it. Let the normal
    # locked transition wait and recheck ownership and state in that case.
    with c.pipeline():
        written = c.execute(
            f"""WITH changed AS (
                UPDATE orders SET status='READY',updated_at=clock_timestamp()
                WHERE id=%s AND restaurant_id=%s AND fleet=%s AND status='ACCEPTED' AND paid
                RETURNING *
            ){KITCHEN_EVENTS}, queued AS (
                INSERT INTO dispatch_jobs(order_id,fleet,due)
                SELECT id,fleet,updated_at FROM changed
            )
            SELECT {KITCHEN_VIEW} FROM changed o""",
            (oid, u.id, u.fleet),
        )
    row = written.fetchone()
    if row:
        dispatch.publish(oid, row["updated_at"])
    return row


KITCHEN_SQL = f"""WITH changed AS (
            UPDATE orders SET status=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *
        ){KITCHEN_EVENTS}, queued AS (
            INSERT INTO dispatch_jobs(order_id,fleet,due)
            SELECT id,fleet,%s::timestamptz FROM changed WHERE status='READY'
        )
        SELECT {KITCHEN_VIEW} FROM changed o"""


def accept_paid(u, oid):
    """Spend one status token and accept an already visible paid order atomically."""
    u.check("restaurant")
    # UPDATE rechecks the predicates after concurrent cancellation or acceptance.
    # An uncommitted payment isn't visible to this snapshot. In that case the
    # normal locked transition waits and reads the timeline in a fresh statement.
    row = standalone(
        f"""WITH budget AS ({BUDGET_SQL}), changed AS (
            UPDATE orders SET status='ACCEPTED',updated_at=clock_timestamp()
            WHERE id=%s AND restaurant_id=%s AND fleet=%s AND status='PLACED' AND paid
              AND (SELECT retry_after FROM budget)=0
            RETURNING *
        ){KITCHEN_EVENTS}
        SELECT budget.retry_after,{KITCHEN_VIEW} FROM budget LEFT JOIN changed o ON true""",
        *budget_args("status", u.id),
        oid,
        u.id,
        u.fleet,
    )
    check_budget(row)
    return row if row["id"] is not None else None


def kitchen_change(c, oid, status, due):
    """The locked, paid order cannot have a rider before its first READY commit."""
    if due is None:
        return one(c, KITCHEN_SQL, status, oid, due)
    # Both paths use the same database timestamp. Send the SQL before
    # awaiting the broker so its round trip overlaps the database work.
    # A consumer waits on the order lock until commit. Failed SQL or
    # publication rolls back the job, so a stray callback has no matching job.
    with c.pipeline():
        changed = c.execute(KITCHEN_SQL, (status, oid, due))
        dispatch.publish(oid, due)
    return changed.fetchone()


def verify(raw, signature):
    parts = re.fullmatch(r"t=(\d{1,12}),\s*v1=([\da-fA-F]{64})", signature or "")
    require(parts, 401, "INVALID_SIGNATURE", "A signed payment is required.")
    ts, sig = parts.groups()
    digest = hmac.new(
        os.environ["WEBHOOK_SECRET"].encode(), ts.encode() + b"." + raw, "sha256"
    ).hexdigest()
    require(
        hmac.compare_digest(sig.lower(), digest) and abs(time.time() - int(ts)) <= 300,
        401,
        "INVALID_SIGNATURE",
        "Invalid or stale payment signature.",
    )
    try:
        return Payment.model_validate_json(raw)
    except ValidationError:
        raise Error(
            422, "INVALID_PAYMENT", "Expected a payment.succeeded event with order_id and amount."
        )


def pay(p):
    oid = p.data.order_id
    # Every mutation depends on the winning receipt. Invalid and duplicate
    # events return a reason without writing anything, even in autocommit.
    row = standalone(
        """WITH locked AS (
            SELECT id,total,status,paid FROM orders WHERE id=%s FOR UPDATE
        ), receipt AS (
            INSERT INTO payments(id,order_id,amount,outcome)
            SELECT %s,id,total,CASE WHEN status='CANCELLED' THEN 'REVIEW' ELSE 'SUCCEEDED' END
            FROM locked WHERE total=%s AND NOT paid
            ON CONFLICT DO NOTHING RETURNING order_id,outcome
        ), paid AS (
            UPDATE orders o SET paid=true FROM receipt r
            WHERE o.id=r.order_id AND r.outcome='SUCCEEDED'
        ), logged AS (
            INSERT INTO events(order_id,event) SELECT order_id,'PAYMENT_' || outcome FROM receipt
        )
        SELECT l.total,l.paid,r.outcome FROM locked l LEFT JOIN receipt r ON r.order_id=l.id""",
        oid,
        p.id,
        p.data.amount,
    )
    require(row, 404, "ORDER_NOT_FOUND", "Unknown order.")
    require(p.data.amount == row["total"], 409, "AMOUNT_MISMATCH", "Payment must match the order total.")
    require(not row["paid"], 409, "PAYMENT_REPLAY", "Payment already processed.")
    require(row["outcome"], 409, "PAYMENT_REPLAY", "Event already processed.")
    return {"order_id": oid, "payment_status": row["outcome"]}
