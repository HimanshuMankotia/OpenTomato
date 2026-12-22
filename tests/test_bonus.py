"""Exercise real API traffic and database locks in the same isolated DB as test_delivery."""

from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from uuid import UUID, uuid4

import pytest
import test_delivery
from test_delivery import (
    headers,
    near,
    offers,
    ping,
    pytestmark,  # noqa: F401
    ready,
    setup,
    status,
    take,
)

from tomato import limits
from tomato.core import Error, db, token
from tomato.dispatch import process

api = test_delivery.api


def details(client, order, who):
    return client.get(f"/api/orders/{order['id']}/dispatch", headers=headers(who))


def test_acceptance_rechecks_pickup_and_cancellation(api):
    u, s, (r,), other = setup(api, n=1)
    ping(api, r)
    a, b = ready(api, u, s), ready(api, other, s)
    for row in (a, b):
        assert process(UUID(row["id"]))
    first, second = offers(api, r)
    assert not take(api, r, first).json()["batch"]
    assert status(api, r, a, "PICKED_UP").status_code == 200
    assert not take(api, r, second).json()["batch"]
    evidence = details(api, b, other).json()
    assert evidence["decision"] == "NOT_READY" and evidence["route"] is None
    assert details(api, b, u).status_code == 404
    assert details(api, b, r).json()["phases_seconds"]["kitchen"] >= 0
    assert status(api, {"token": token(uuid4(), "admin", uuid4())}, b, "CANCELLED").is_success
    assert details(api, a, u).json()["route"] is None


def test_parallel_acceptance_stop_privacy_and_partner_release(api):
    u, s, (r,), other = setup(api, n=1)
    ping(api, r)
    a, b = ready(api, u, s), ready(api, other, s)
    for row in (a, b):
        assert process(UUID(row["id"]))
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda offer: take(api, r, offer), offers(api, r)))
    assert len(results) == 2 and all(res.status_code == 200 for res in results)
    for current, actor, partner in ((a, u, b), (b, other, a)):
        response = details(api, current, actor)
        assert partner["id"] not in response.text and partner["customer_id"] not in response.text
        assert set(response.json()["route"]) == {"earlier_stop", "extra_seconds"}
        assert details(api, current, r).json()["route"]["saving_pct"] == 50
        assert response.json()["decision"] == "COMPATIBLE_BATCH"
    admin = {"token": token(uuid4(), "admin", uuid4())}
    assert status(api, admin, b, "CANCELLED").is_success
    assert details(api, a, u).json()["route"] is None
    assert not api.get("/api/orders/" + a["id"], headers=headers(u)).json()["batch"]


def test_local_pressure_counts_slots_and_ignores_pending(api):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r)
    a, b, c = [ready(api, u, s) for _ in range(3)]
    for o, waiting, free in ((a, 3, 2), (b, 2, 1), (c, 1, 0)):
        assert process(UUID(o["id"]))
        zone = details(api, o, u).json()["zone"]
        assert (zone["waiting"], zone["free_slots"]) == (waiting, free)
    assert details(api, c, u).json()["zone"]["level"] == "CRITICAL"


@pytest.mark.parametrize(
    "offset,expected", [(0.026, True), (0.028, False), (0.053, True), (0.055, False)]
)
def test_exact_radius_and_expansion_cap(api, offset, expected):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r, near | {"lat": near["lat"] + offset})
    o = ready(api, u, s)
    if offset > 0.05:
        ready(api, u, s)
    assert process(UUID(o["id"]))
    assert bool(offers(api, r)) is expected


def test_bucket_concurrency_refill_and_independence(monkeypatch):
    caller = uuid4()
    monkeypatch.setitem(limits.BUDGETS, "test", (1, 5))

    def attempt(_):
        try:
            limits.limit("test", caller)
            return True
        except Error as e:
            assert e.status == 429 and 0 < e.retry_after <= 60
            return False

    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(attempt, range(24))) == 5
    limits.limit("test", uuid4())
    limits.limit("accept", caller)
    with db() as c:
        c.execute(
            "UPDATE rate_buckets SET next_at=next_at-interval '60 seconds' WHERE bucket=%s",
            (f"test:{caller}",),
        )
    assert attempt(0) and not attempt(0)


def test_optional_work_backpressure_protects_payment_and_accept(api, monkeypatch):
    u, s, (r,), _ = setup(api, n=1)
    ping(api, r)
    monkeypatch.setattr(limits, "_optional", BoundedSemaphore(1))
    with limits.optional_work():
        o = ready(api, u, s)
        assert process(UUID(o["id"]))
        response = api.post(
            "/api/support/ask", headers=headers(u), json={"order_id": o["id"], "question": "where?"}
        )
        assert response.status_code == 503 and int(response.headers["Retry-After"]) > 0
        assert take(api, r, offers(api, r)[0]).status_code == 200
        assert status(api, r, o, "PICKED_UP").is_success
        assert status(api, r, o, "DELIVERED").is_success


def test_gps_burst_is_per_rider_and_retryable(api, monkeypatch):
    _, _, (a, b), _ = setup(api)
    monkeypatch.setitem(limits.BUDGETS, "gps", (1, 1))
    ping(api, a)
    error = api.post(f"/api/riders/{a['id']}/location", headers=headers(a), json=near)
    assert error.status_code == 429 and 0 < int(error.headers["Retry-After"]) <= 60
    assert ping(api, b)["updated"]
