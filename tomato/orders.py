import hashlib
import hmac
import json
import os
import re
import time
from uuid import uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from .core import Error, one, require, token
from .dispatch import enqueue, release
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


def create(c, u, b, key):
    u.check("customer")
    require(b.customer_id in (None, u.id), 403, "FORBIDDEN", "Cannot order for another customer.")
    payload = b.model_dump(mode="json")
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    # Use one statement for the pickup lookup, insertion and initial event.
    # ON CONFLICT can see an uncommitted rival invisible to this statement's
    # snapshot. A losing writer reads the committed fingerprint separately.
    row = one(
        c,
        """WITH shop AS (
            SELECT id,lat,lng FROM actors WHERE id=%s AND role='restaurant' AND fleet=%s
        ), created AS (
            INSERT INTO orders(fleet,customer_id,restaurant_id,idempotency_key,fingerprint,
                total,items,pickup_lat,pickup_lng,lat,lng,prep_minutes)
            SELECT %s,customer.id,shop.id,%s,%s,%s,%s,shop.lat,shop.lng,
                coalesce(%s,customer.lat),coalesce(%s,customer.lng),%s
            FROM shop CROSS JOIN actors customer WHERE customer.id=%s
            ON CONFLICT(customer_id,idempotency_key) DO NOTHING RETURNING id
        ), logged AS (
            INSERT INTO events(order_id,event) SELECT id,'PLACED' FROM created RETURNING order_id
        )
        SELECT EXISTS(SELECT FROM shop) AS found,(SELECT order_id FROM logged) AS id""",
        b.restaurant_id,
        u.fleet,
        u.fleet,
        key,
        fingerprint,
        b.total,
        Jsonb(payload["items"]),
        b.delivery.lat if b.delivery else None,
        b.delivery.lng if b.delivery else None,
        b.prep_minutes,
        u.id,
    )
    require(row["found"], 404, "RESTAURANT_NOT_FOUND", "Restaurant not found in this fleet.")
    if row["id"] is not None:
        return row["id"], True
    orig = one(
        c, "SELECT id,fingerprint FROM orders WHERE customer_id=%s AND idempotency_key=%s", u.id, key
    )
    require(
        orig["fingerprint"] == fingerprint,
        409,
        "IDEMPOTENCY_CONFLICT",
        "Key already used with different order data.",
    )
    return orig["id"], False


def transition(c, u, oid, status):
    o = one(c, "SELECT * FROM orders WHERE id=%s FOR UPDATE", oid)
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
        release(c, o)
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
        if status == "READY":
            enqueue(c, o)
        if status == "DELIVERED":
            release(c, o)
    c.execute(
        """WITH changed AS (
           UPDATE orders SET status=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING id,status
        ) INSERT INTO events(order_id,event) SELECT id,status FROM changed""",
        (status, oid),
    )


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


def pay(c, p):
    oid = p.data.order_id
    o = one(c, "SELECT * FROM orders WHERE id=%s FOR UPDATE", oid)
    require(o, 404, "ORDER_NOT_FOUND", "Unknown order.")
    require(p.data.amount == o["total"], 409, "AMOUNT_MISMATCH", "Payment must match the order total.")
    outcome = "REVIEW" if o["status"] == "CANCELLED" else "SUCCEEDED"
    require(not o["paid"], 409, "PAYMENT_REPLAY", "Payment already processed.")
    # Only the winning payment can advance paid state or create a timeline entry.
    inserted = one(
        c,
        """WITH receipt AS (
            INSERT INTO payments(id,order_id,amount,outcome) VALUES(%s,%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING order_id,outcome
        ), paid AS (
            UPDATE orders o SET paid=true FROM receipt r
            WHERE o.id=r.order_id AND r.outcome='SUCCEEDED'
        )
        INSERT INTO events(order_id,event) SELECT order_id,'PAYMENT_' || outcome FROM receipt
        RETURNING id""",
        p.id,
        oid,
        p.data.amount,
        outcome,
    )
    require(inserted, 409, "PAYMENT_REPLAY", "Event already processed.")
    return {"order_id": oid, "payment_status": outcome}
