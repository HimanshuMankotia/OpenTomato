"""Black-box HTTP assertions plus Postgres checks at deliberately contested boundaries."""

import hmac
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app import app
from tomato.core import db, one, token
from tomato.dispatch import process

pytestmark = pytest.mark.skipif(
    os.getenv("ALLOW_DB_TESTS") != "1", reason="use an isolated migrated test database"
)
near = {"lat": 12.971, "lng": 77.594}


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def headers(a):
    return {"Authorization": "Bearer " + a["token"]}


def race(fn, n=24):
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(fn, range(n)))


def setup(api, capacity=2, n=2):
    a = api.post(
        "/api/eval/actors",
        json=dict(riders=n, restaurants=1, customers=2, near=near, rider_capacity=capacity),
    ).json()
    return a["customers"][0], a["restaurants"][0], a["riders"], a["customers"][1]


def create(api, u, s, key=None, total=45.50):
    return api.post(
        "/api/orders",
        headers=headers(u) | {"Idempotency-Key": key or str(uuid4())},
        json={"restaurant_id": s["id"], "total": total, "delivery": near | {"lng": 77.60}},
    )


def sign(o, offset=0, amount=None):
    raw = json.dumps(
        {
            "id": str(uuid4()),
            "type": "payment.succeeded",
            "data": {"order_id": o["id"], "amount": amount or o["total"]},
        },
        indent=1,
    ).encode()
    ts = str(int(time.time()) + offset)
    digest = hmac.new(
        os.environ["WEBHOOK_SECRET"].encode(), ts.encode() + b"." + raw, "sha256"
    ).hexdigest()
    return dict(content=raw, headers={"X-Signature": f"t={ts},v1={digest}"})


def status(api, a, o, next):
    return api.post("/api/orders/" + o["id"] + "/status", headers=headers(a), json={"status": next})


def ready(api, u, s):
    o = create(api, u, s).json()
    assert api.post("/api/payments/webhook", **sign(o)).status_code == 200
    for step in ("ACCEPTED", "READY"):
        assert status(api, s, o, step).status_code == 200
    return o


def ping(api, r, p=near):
    res = api.post(f"/api/riders/{r['id']}/location", json=p, headers=headers(r))
    assert res.status_code == 200, res.text
    return res.json()


def offers(api, r):
    return api.get(f"/api/riders/{r['id']}/offers", headers=headers(r)).json()["offers"]


def take(api, r, f):
    return api.post(f"/api/riders/{r['id']}/offers/{f['offer_id']}/accept", headers=headers(r))


def test_checkout_and_payment_races(api):
    u, s, rs, other = setup(api)
    copies = race(lambda _: create(api, u, s, "checkout"), 100)
    assert sorted(r.status_code for r in copies) == [200] * 99 + [201]
    assert len({r.json()["id"] for r in copies}) == 1
    o = copies[0].json()
    assert create(api, u, s, "checkout", 65).status_code == 409
    assert status(api, s, o, "ACCEPTED").status_code == 409
    assert status(api, u, o, "ACCEPTED").status_code == 403
    assert api.get("/api/orders/" + o["id"], headers=headers(other)).status_code == 404
    assert api.get("/api/orders/" + o["id"]).status_code == 401
    assert (
        api.post(
            "/api/support/ask", headers=headers(other), json={"order_id": o["id"], "question": "where?"}
        ).status_code
        == 404
    )
    url = "/api/payments/webhook"
    assert api.post(url, **sign(o, -301)).status_code == 401
    assert api.post(url, **sign(o, amount=10)).status_code == 409
    signed = sign(o)
    assert api.post(url, **(signed | {"content": signed["content"] + b" "})).status_code == 401
    assert sorted(race(lambda _: api.post(url, **signed).status_code, 50)) == [200] + [409] * 49
    assert status(api, s, o, "READY").status_code == 409
    assert status(api, s, o, "ACCEPTED").status_code == 200
    assert status(api, s, o, "CANCELLED").status_code == 200


def test_parallel_timeout_late_accept_and_delivery(api):
    u, s, (a, b), _ = setup(api)
    ping(api, a)
    ping(api, b, near | {"lng": 77.595})
    o = ready(api, u, s)
    oid = UUID(o["id"])
    assert not offers(api, a)
    assert sum(race(lambda _: process(oid), 50)) == 1
    f = offers(api, a)[0]
    assert not offers(api, b)
    assert take(api, b, f).status_code == 404
    with db() as c:
        c.execute("UPDATE offers SET expires_at=now() WHERE id=%s", (f["offer_id"],))
        c.execute("UPDATE dispatch_jobs SET due=now() WHERE order_id=%s", (oid,))
    assert take(api, a, f).status_code == 409
    assert process(oid)
    g = offers(api, b)[0]
    assert take(api, a, f).status_code == 409
    accepted = race(lambda _: take(api, b, g), 50)
    assert all(r.status_code == 200 and r.json()["rider_id"] == b["id"] for r in accepted)
    with db() as c:
        assert one(c, "SELECT count(*) n FROM assignments WHERE order_id=%s", oid)["n"] == 1
    assert status(api, a, o, "PICKED_UP").status_code == 404
    assert status(api, b, o, "PICKED_UP").status_code == 200
    before = api.get("/api/orders/" + str(oid), headers=headers(u)).json()["eta_seconds"]
    ping(api, b, near | {"lng": 77.599})
    assert api.get("/api/orders/" + str(oid), headers=headers(u)).json()["eta_seconds"] < before
    with db() as c:
        c.execute("UPDATE locations SET seen=now()-interval '61 seconds' WHERE rider_id=%s", (b["id"],))
    reply = api.post(
        "/api/support/ask",
        headers=headers(u),
        json={"order_id": str(oid), "question": "Why is my order late?"},
    ).json()
    assert reply["delay_reason"] == "RIDER_OFFLINE" and reply["eta_seconds"] is None
    assert status(api, b, o, "DELIVERED").status_code == 200
    assert "DELIVERED" in api.get("/api/orders/" + str(oid) + "/track", headers=headers(u)).text
    assert status(api, b, o, "CANCELLED").status_code == 409


def test_slot_contention_and_release(api):
    u, s, (a,), _ = setup(api, n=1)
    ping(api, a)
    orders = race(lambda _: UUID(ready(api, u, s)["id"]), 30)
    race(lambda i: process(orders[i]), len(orders))
    current = offers(api, a)
    assert len(current) == 2
    for offer in current:
        assert take(api, a, offer).status_code == 200
    view = api.get("/api/orders/" + current[0]["order_id"], headers=headers(u)).json()
    assert view["batch"]
    assert status(api, a, view, "PICKED_UP").status_code == 200
    assert status(api, a, view, "DELIVERED").status_code == 200
    with db() as c:
        c.execute("UPDATE dispatch_jobs SET due=now() WHERE order_id=ANY(%s)", (orders,))
    race(lambda i: process(orders[i]), len(orders))
    assert len(offers(api, a)) == 1


def test_offline_and_cancellation(api):
    u, s, (a, b), _ = setup(api)
    ping(api, a)
    assert not ping(api, a, near | {"captured_at": "2020-01-01T00:00:00Z"})["updated"]
    with db() as c:
        c.execute("UPDATE locations SET seen=now()-interval '60 seconds' WHERE rider_id=%s", (a["id"],))
    ping(api, b, near | {"lng": 77.596})
    o = ready(api, u, s)
    assert process(UUID(o["id"]))
    assert not offers(api, a)
    f = offers(api, b)[0]
    admin = {"token": token(uuid4(), "admin", uuid4())}
    assert status(api, admin, o, "CANCELLED").status_code == 200
    assert take(api, b, f).status_code == 409


def test_surge_and_roles(api):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r, near | {"lat": near["lat"] + 0.04})
    a = ready(api, u, s)
    ready(api, u, s)
    process(UUID(a["id"]))
    assert set(offers(api, r)[0]) == {"order_id", "offer_id"}
    assert api.get(f"/api/riders/{r['id']}/offers?details=true", headers=headers(r)).json()["offers"][0][
        "surge"
    ]
    assert api.get("/api/ops/delays", headers=headers(u)).status_code == 403
    assert (
        api.post("/api/riders/" + r["id"] + "/location", headers=headers(u), json=near).status_code
        == 403
    )
    assert (
        api.post(
            "/api/riders/" + r["id"] + "/location", headers=headers(r), json=near | {"lat": 99}
        ).status_code
        == 422
    )


def test_contract_and_rate_window(api):
    schema = api.get("/openapi.json").json()
    for method, path in [
        ("post", "/api/eval/actors"),
        ("post", "/api/orders"),
        ("post", "/api/orders/{id}/status"),
        ("post", "/api/riders/{id}/location"),
        ("get", "/api/riders/{id}/offers"),
        ("post", "/api/riders/{id}/offers/{offerId}/accept"),
        ("get", "/api/orders/{id}"),
        ("get", "/api/orders/{id}/track"),
        ("post", "/api/payments/webhook"),
        ("post", "/api/support/ask"),
    ]:
        assert method in schema["paths"][path]
    u, s, _, _ = setup(api)
    o = create(api, u, s).json()
    for i in range(16):
        res = api.post(
            "/api/support/ask",
            headers=headers(u),
            json={"order_id": o["id"], "question": "why is it late?"},
        )
        if i < 15:
            assert res.status_code == 200
            assert res.json()["delay_reason"] == "PAYMENT_PENDING"
            assert res.json()["eta_seconds"] is None
            assert set(res.json()["tools_used"]) == {
                "get_order_status",
                "get_current_eta",
                "get_order_timeline",
                "get_rider_location",
                "classify_delivery_delay",
            }
        else:
            assert res.status_code == 429 and res.json()["error"]["code"] == "RATE_LIMITED"


def test_bad_batch_does_not_consume_second_slot(api):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r)
    first = ready(api, u, s)
    process(UUID(first["id"]))
    take(api, r, offers(api, r)[0])
    other = api.post(
        "/api/orders",
        headers=headers(u) | {"Idempotency-Key": str(uuid4())},
        json={
            "restaurant_id": s["id"],
            "items": [{"name": "Meal", "quantity": 2, "price": 60.25}],
            "delivery": near | {"lng": 77.54},
        },
    ).json()
    assert other["total"] == 120.5
    # The pickup is in common but the direct route to this stop is in the opposite direction.
    with db() as c:
        c.execute("UPDATE orders SET lng=77.64 WHERE id=%s", (first["id"],))
    assert api.post("/api/payments/webhook", **sign(other)).status_code == 200
    for step in ("ACCEPTED", "READY"):
        assert status(api, s, other, step).status_code == 200
    process(UUID(other["id"]))
    assert offers(api, r) == []
