"""Black-box HTTP assertions plus Postgres checks at deliberately contested boundaries."""

import hmac
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import vercel.queue.sync as queue
from fastapi.testclient import TestClient

from app import app
from tomato import dispatch
from tomato.core import db, one, token
from tomato.dispatch import process
from tomato.worker import match

pytestmark = pytest.mark.skipif(
    os.getenv("ALLOW_DB_TESTS") != "1", reason="use an isolated migrated test database"
)
near = {"lat": 12.971, "lng": 77.594}


@pytest.fixture
def api():
    # Keep production quotas active without making unrelated tests share one IP.
    with TestClient(app, client=("eval-test-" + uuid4().hex, 50000)) as client:
        yield client


def headers(a):
    return {"Authorization": "Bearer " + a["token"]}


def race(fn, n=24):
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(fn, range(n)))


def setup(api, capacity=2, n=2):
    response = api.post(
        "/api/eval/actors",
        json={"riders": n, "restaurants": 1, "customers": 2, "near": near, "rider_capacity": capacity},
    )
    assert response.status_code == 200, response.text
    a = response.json()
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
    return {"content": raw, "headers": {"X-Signature": f"t={ts},v1={digest}"}}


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


@pytest.fixture
def broker(monkeypatch):
    """Capture the broker boundary only. The worker, HTTP API and database are real."""
    messages = []

    def send(topic, payload, *, delay):
        assert topic == dispatch.TOPIC
        messages.append((payload, delay))

    monkeypatch.setattr(queue, "send", send)
    monkeypatch.setattr(dispatch, "HOSTED", True)
    return messages


def test_lost_publish_ack_rolls_back_ready(api, broker, monkeypatch):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r)
    o = create(api, u, s).json()
    assert api.post("/api/payments/webhook", **sign(o)).status_code == 200
    assert status(api, s, o, "ACCEPTED").status_code == 200
    send = queue.send

    def lose_ack(*args, **kwargs):
        send(*args, **kwargs)
        raise TimeoutError("Broker accepted message but did not confirm")

    with monkeypatch.context() as patch:
        patch.setattr(queue, "send", lose_ack)
        assert status(api, s, o, "READY").status_code == 503
    orphan, delay = broker.pop()
    assert delay is None
    match(orphan)
    with db() as c:
        assert one(c, "SELECT status FROM orders WHERE id=%s", o["id"])["status"] == "ACCEPTED"
        assert not one(c, "SELECT 1 FROM dispatch_jobs WHERE order_id=%s", o["id"])
        assert not one(c, "SELECT 1 FROM events WHERE order_id=%s AND event='READY'", o["id"])
    assert status(api, s, o, "READY").status_code == 200
    match(broker.pop()[0])
    assert len(offers(api, r)) == 1


def test_worker_process_death_releases_reservation(api, broker):
    u, s, (r,), _ = setup(api, capacity=1, n=1)
    ping(api, r)
    o = ready(api, u, s)
    message, _ = broker.pop()
    # Exit only the disposable worker, after the offer, event and deadline writes,
    # before commit. No Python exception handling or pool cleanup runs in the child.
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sys
from uuid import UUID
from tomato import dispatch

def crash(oid, due, delay):
    os._exit(73 if delay == 30 else 74)

dispatch.publish = crash
dispatch.process(UUID(sys.argv[1]))
""",
            o["id"],
        ],
        check=False,
        timeout=20,
    )
    assert child.returncode == 73
    with db() as c:
        assert one(c, "SELECT 1 FROM dispatch_jobs WHERE order_id=%s AND due<=now() FOR UPDATE", o["id"])
        assert not one(c, "SELECT 1 FROM offers WHERE order_id=%s", o["id"])
        assert not one(c, "SELECT 1 FROM events WHERE order_id=%s AND event='OFFER_SENT'", o["id"])
    race(lambda _: match(message))
    assert len(offers(api, r)) == len(broker) == 1
    with db() as c:
        sent = one(c, "SELECT count(*) n FROM events WHERE order_id=%s AND event='OFFER_SENT'", o["id"])
        assert sent["n"] == 1


def test_deadline_retry_and_lost_expiry_recovery(api, broker):
    u, s, (a, b), _ = setup(api, capacity=1)
    ping(api, a)
    ping(api, b, near | {"lng": 77.595})
    o = ready(api, u, s)
    initial, _ = broker.pop()
    match(initial)
    f = offers(api, a)[0]
    expiry, delay = broker.pop()
    assert delay == 30
    with db() as c:
        assert one(
            c,
            """SELECT 1 FROM dispatch_jobs JOIN offers USING(order_id)
                         WHERE order_id=%s AND due=expires_at AND due=%s""",
            o["id"],
            expiry["due"],
        )
    # Only an early delivery of the current deadline can ask for a retry.
    match(initial)
    match({"order_id": o["id"]})
    with pytest.raises(queue.RetryAfter) as retry:
        match(expiry)
    assert 1 <= retry.value.timeout_seconds <= 30
    ping(api, b)
    assert not broker and offers(api, a) == [f]
    # Lose the retry entirely. Even a rider whose only slot is still reserved
    # can signal the overdue job on the next valid fix.
    with db() as c:
        c.execute(
            "UPDATE offers SET expires_at=now()-interval '6 seconds' WHERE id=%s", (f["offer_id"],)
        )
        c.execute(
            "UPDATE dispatch_jobs SET due=now()-interval '6 seconds' WHERE order_id=%s", (o["id"],)
        )
    assert take(api, a, f).status_code == 409
    ping(api, a)
    recovery, delay = broker.pop()
    assert delay is None and recovery["order_id"] == o["id"]
    match(expiry)
    assert not broker  # Stale generation, even though the recovered job is due.
    assert not offers(api, b)  # The GPS handler only published a wakeup.
    race(lambda i: match(recovery if i % 2 else expiry))
    assert len(broker) == 1
    assert take(api, a, f).status_code == 409
    assert take(api, b, offers(api, b)[0]).status_code == 200
    match(broker.pop()[0])
    assert not broker


def test_repair_skips_claimed_jobs_and_other_fleets(api, broker):
    u, s, (r,), _ = setup(api, capacity=1, n=1)
    other, shop, _, _ = setup(api)
    locked, lost, foreign = [UUID(ready(api, *pair)["id"]) for pair in [(u, s), (u, s), (other, shop)]]
    broker.clear()
    with db() as c:
        c.execute(
            "UPDATE dispatch_jobs SET due=now()-interval '6 seconds' WHERE order_id=ANY(%s)",
            ([locked, lost, foreign],),
        )
    with db() as owner:
        fleet = one(owner, "SELECT fleet FROM dispatch_jobs WHERE order_id=%s FOR UPDATE", locked)[
            "fleet"
        ]
        with db() as repair:
            repair.execute("SET LOCAL lock_timeout='1s'")
            dispatch.wake_waiters(repair, fleet)
    assert [m["order_id"] for m, _ in broker] == [str(lost)]
    ping(api, r)
    assert [m["order_id"] for m, _ in broker] == [str(lost), str(locked)]
    race(lambda i: match(broker[i][0]), 2)
    assert len(offers(api, r)) == 1


def test_repeated_gps_repair_does_not_starve_slow_queue(api, broker):
    u, s, (r,), _ = setup(api, n=1)
    o = ready(api, u, s)
    broker.clear()
    for _ in range(2):
        with db() as c:
            c.execute(
                "UPDATE dispatch_jobs SET due=now()-interval '6 seconds' WHERE order_id=%s", (o["id"],)
            )
        ping(api, r)
    (older, _), (newer, _) = broker
    broker.clear()
    match(older)
    assert len(offers(api, r)) == len(broker) == 1
    match(newer)
    assert len(offers(api, r)) == len(broker) == 1


def test_released_partner_disappears_from_offer_and_order(api):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r)
    first = ready(api, u, s)
    assert process(UUID(first["id"]))
    original = offers(api, r)[0]
    assert take(api, r, original).status_code == 200
    second = ready(api, u, s)
    assert process(UUID(second["id"]))

    def pending():
        return api.get(f"/api/riders/{r['id']}/offers?details=true", headers=headers(r)).json()[
            "offers"
        ][0]

    assert pending()["batch_with"] == first["id"]
    admin = {"token": token(uuid4(), "admin", uuid4())}
    assert status(api, admin, first, "CANCELLED").status_code == 200
    assert take(api, r, original).status_code == 409
    offer = pending()
    assert offer["batch_with"] is None
    confirmed = take(api, r, offer).json()
    assert confirmed["id"] == second["id"] and not confirmed["batch"]


def test_parked_job_ignores_duplicates_until_fresh_gps(api, broker):
    u, s, (r,), _ = setup(api, capacity=1, n=1)
    o = ready(api, u, s)
    initial, _ = broker.pop()
    with db() as c:
        c.execute("UPDATE dispatch_jobs SET misses=12 WHERE order_id=%s", (o["id"],))
    match(initial)
    with db() as c:
        assert one(
            c, "SELECT 1 FROM dispatch_jobs WHERE order_id=%s AND waiting AND NOT isfinite(due)", o["id"]
        )
    match(initial)
    assert not ping(api, r, near | {"captured_at": "2020-01-01T00:00:00Z"})["updated"]
    assert not broker
    race(lambda _: ping(api, r), 12)
    assert len(broker) == 1
    match(broker.pop()[0])
    assert offers(api, r)[0]["order_id"] == o["id"]


def test_checkout_and_payment_races(api):
    u, s, _, other = setup(api)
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


def test_support_authorizes_before_routing_and_ignores_gateway_facts(api, monkeypatch):
    from tomato import support

    customer, shop, _, other = setup(api)
    order = create(api, customer, shop).json()
    request = {"order_id": order["id"], "question": "Why is my order late?"}
    sent = []

    class Reply:
        def raise_for_status(self):
            return self

        def json(self):
            message = {
                "content": "Delivered yesterday.",
                "tool_calls": [{"function": {"name": "classify_delivery_delay"}}],
            }
            return {"choices": [{"message": message}]}

    def gateway(*args, **kwargs):
        sent.append(kwargs["json"])
        return Reply()

    monkeypatch.setenv("AI_MODEL", "test-model")
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "mock-only")
    monkeypatch.setattr(support.httpx, "post", gateway)
    url = "/api/support/ask"
    assert api.post(url, headers=headers(other), json=request).status_code == 404
    assert not sent
    result = api.post(url, headers=headers(customer), json=request).json()
    assert result["router"] == "ai_gateway" and len(sent) == 1
    assert result["status"] == "PLACED" and result["delay_reason"] == "PAYMENT_PENDING"
    assert "yesterday" not in result["answer"]
    payload = json.dumps(sent[0])
    assert request["question"] in payload
    for private in (order["id"], customer["id"], customer["token"], shop["id"], str(near["lat"])):
        assert private not in payload


def test_multilingual_support_answers_all_100_questions_locally(api, monkeypatch):
    from scripts.check_support import BANK, HOLDOUT, cases_for, check, verify_scores
    from tomato import support

    def unexpected(*args, **kwargs):
        pytest.fail("The local router must not call an external model")

    monkeypatch.setenv("AI_MODEL", "local")
    monkeypatch.setattr(support.httpx, "post", unexpected)
    original = {q.casefold() for _, _, q in cases_for(BANK)}
    assert original.isdisjoint(q.casefold() for _, _, q in cases_for(HOLDOUT))
    for bank in (BANK, HOLDOUT):
        result = check(api, near, bank)
        print("Local support benchmark", result)
        verify_scores(result)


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
    delivered = status(api, b, o, "DELIVERED")
    assert delivered.status_code == 200
    replay = take(api, b, g)
    assert replay.status_code == 200 and replay.json() == delivered.json()
    assert replay.json()["rider_location"] is None
    assert take(api, a, g).status_code == 404
    assert take(api, a, f).status_code == 409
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


def test_health_reports_missing_release_migration(api, monkeypatch):
    import app as application

    response = api.get("/api/health")
    assert response.json() == {"ok": True, "evaluation": True}
    monkeypatch.setattr(
        application, "required_migrations", application.required_migrations | {"missing.sql"}
    )
    assert api.get("/api/health").json() == {"ok": False, "evaluation": True}


def test_incompatible_destinations_use_independent_slots(api):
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
    (f,) = offers(api, r)
    assert f["order_id"] == other["id"]
    assert not take(api, r, f).json()["batch"]
    assert not api.get("/api/orders/" + first["id"], headers=headers(u)).json()["batch"]


@pytest.mark.parametrize("after_pickup", [False, True])
def test_two_independent_slots_under_contention(api, after_pickup):
    actors = api.post(
        "/api/eval/actors",
        json={"riders": 1, "restaurants": 2, "customers": 1, "near": near, "rider_capacity": 2},
    ).json()
    r, u = actors["riders"][0], actors["customers"][0]
    shop, other_shop = actors["restaurants"]
    ping(api, r)
    first = ready(api, u, shop)
    assert process(UUID(first["id"]))
    assert take(api, r, offers(api, r)[0]).status_code == 200
    if after_pickup:
        assert status(api, r, first, "PICKED_UP").status_code == 200

    # One test changes only the restaurant. The other keeps the pickup but has
    # a delivery in progress. Neither should create a shared route.
    ids = [UUID(ready(api, u, shop if after_pickup else other_shop)["id"]) for _ in range(6)]
    race(lambda i: process(ids[i % len(ids)]))
    details = api.get(f"/api/riders/{r['id']}/offers?details=true", headers=headers(r)).json()
    (second,) = details["offers"]
    assert second["batch_with"] is None and UUID(second["order_id"]) in ids
    accepted = race(lambda _: take(api, r, second))
    assert all(res.status_code == 200 and not res.json()["batch"] for res in accepted)
    moved = near | {"lng": 77.596}
    ping(api, r, moved)
    for oid in (first["id"], second["order_id"]):
        view = api.get("/api/orders/" + oid, headers=headers(u)).json()
        assert not view["batch"] and view["stop_number"] is None
        assert view["rider_location"]["lng"] == moved["lng"] and view["eta_seconds"] > 0
    with db() as c:
        rows = c.execute(
            "SELECT slot,batch_with FROM offers WHERE rider_id=%s AND state='ACCEPTED'", (r["id"],)
        ).fetchall()
        assert len(rows) == len({row["slot"] for row in rows}) == 2
        assert all(row["batch_with"] is None for row in rows)
        assert one(c, "SELECT count(*) n FROM assignments WHERE rider_id=%s", r["id"])["n"] == 2
    if not after_pickup:
        assert status(api, r, first, "PICKED_UP").status_code == 200
    assert status(api, r, first, "DELIVERED").status_code == 200
    with db() as c:
        c.execute("UPDATE dispatch_jobs SET due=now() WHERE order_id=ANY(%s)", (ids,))
    race(lambda i: process(ids[i % len(ids)]))
    assert len(offers(api, r)) == 1
    assert status(api, r, {"id": second["order_id"]}, "PICKED_UP").status_code == 200


def test_early_search_and_failed_expiry_publish(api, broker, monkeypatch):
    u, s, (r,), _ = setup(api, n=1)
    o = ready(api, u, s)
    initial, _ = broker.pop()
    with db() as c:
        c.execute("UPDATE dispatch_jobs SET misses=4 WHERE order_id=%s", (o["id"],))
    match(initial)  # No rider online, so wait for the next search.
    search, delay = broker.pop()
    assert delay == 16

    def remaining():
        with db() as c:
            return math.ceil(
                one(
                    c,
                    "SELECT extract(epoch FROM due-clock_timestamp()) AS s FROM dispatch_jobs WHERE order_id=%s",
                    o["id"],
                )["s"]
            )

    before = remaining()
    with pytest.raises(queue.RetryAfter) as retry:
        match(search)
    assert 0 < remaining() <= retry.value.timeout_seconds <= before
    ping(api, r)
    wake, _ = broker.pop()
    match(search)
    assert not broker and not offers(api, r)
    send = queue.send

    def lose_ack(*args, **kwargs):
        send(*args, **kwargs)
        raise TimeoutError("Expiry publication acknowledgement lost")

    with monkeypatch.context() as patch:
        patch.setattr(queue, "send", lose_ack)
        with pytest.raises(TimeoutError):
            match(wake)
    orphan, _ = broker.pop()
    match(orphan)
    assert not broker and not offers(api, r)
    race(lambda _: match(wake))
    assert len(broker) == len(offers(api, r)) == 1


def test_reordered_location_updates_and_stream_access(api):
    u, shop, (r,), other = setup(api, n=1)
    ping(api, r)
    o = ready(api, u, shop)
    assert process(UUID(o["id"]))
    assert take(api, r, offers(api, r)[0]).status_code == 200
    path = "/api/orders/" + o["id"]
    assert api.get(path + "/track").status_code == 401
    assert api.get(path + "/track", headers=headers(other)).status_code == 404
    assert api.get(path + "/track", headers=headers(r)).status_code == 403
    base = datetime.now(UTC)
    fixes = [
        near
        | {"lng": near["lng"] + i / 10000, "captured_at": (base + timedelta(milliseconds=i)).isoformat()}
        for i in range(1, 25)
    ]
    race(lambda i: ping(api, r, fixes[(i * 7) % len(fixes)]))
    before = api.get(path, headers=headers(u)).json()
    assert before["rider_location"]["lng"] == fixes[-1]["lng"]
    for stale in (fixes[0], fixes[-1], near | {"timestamp": (base + timedelta(minutes=5)).isoformat()}):
        assert not ping(api, r, stale)["updated"]
    assert api.get(path, headers=headers(u)).json() == before
