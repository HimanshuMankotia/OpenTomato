import hashlib
import hmac
import json
import os
import re
import time
from uuid import uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from .core import Error, event, one, require, token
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
    restaurant = one(
        c,
        "SELECT * FROM actors WHERE id=%s AND role='restaurant' AND fleet=%s",
        b.restaurant_id,
        u.fleet,
    )
    require(restaurant, 404, "RESTAURANT_NOT_FOUND", "Restaurant not found in this fleet.")
    fingerprint = hashlib.sha256(
        json.dumps(b.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    drop = (
        b.delivery.model_dump() if b.delivery else one(c, "SELECT lat,lng FROM actors WHERE id=%s", u.id)
    )
    row = one(
        c,
        """INSERT INTO orders(fleet,customer_id,restaurant_id,idempotency_key,fingerprint,
        total,items,pickup_lat,pickup_lng,lat,lng,prep_minutes)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(customer_id,idempotency_key) DO NOTHING RETURNING id""",
        u.fleet,
        u.id,
        b.restaurant_id,
        key,
        fingerprint,
        b.total,
        Jsonb(b.model_dump(mode="json")["items"]),
        restaurant["lat"],
        restaurant["lng"],
        drop["lat"],
        drop["lng"],
        b.prep_minutes,
    )
    if row:
        event(c, row["id"], "PLACED")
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
    c.execute("UPDATE orders SET status=%s,updated_at=clock_timestamp() WHERE id=%s", (status, oid))
    event(c, oid, status)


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
    inserted = one(
        c,
        """INSERT INTO payments(id,order_id,amount,outcome) VALUES(%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        p.id,
        oid,
        p.data.amount,
        outcome,
    )
    require(inserted, 409, "PAYMENT_REPLAY", "Event already processed.")
    if outcome == "SUCCEEDED":
        c.execute("UPDATE orders SET paid=true WHERE id=%s", (oid,))
    event(c, oid, "PAYMENT_" + outcome)
    return {"order_id": oid, "payment_status": outcome}
