"""Regression tests for query folding, eligibility pruning and grouped demand."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from uuid import UUID

import pytest
import test_delivery
from test_delivery import (
    create,
    headers,
    near,
    offers,
    ping,
    pytestmark,  # noqa: F401
    race,
    ready,
    setup,
    sign,
    status,
    take,
)

from tomato import core, dispatch, limits, orders, pressure
from tomato.core import RADIUS, SURGE_RADIUS, db, one

api = test_delivery.api


def test_write_views_match_reads_and_replay_returns_current_state(api):
    customer, shop, _, _ = setup(api)
    order = create(api, customer, shop, "view").json()

    def read():
        return api.get("/api/orders/" + order["id"], headers=headers(customer)).json()

    assert order == read()
    assert api.post("/api/payments/webhook", **sign(order)).is_success
    for step in ("ACCEPTED", "READY"):
        current = status(api, shop, order, step).json()
        assert current["status"] == step and current == read()
    assert [e["event"] for e in current["timeline"]] == [
        "PLACED",
        "PAYMENT_SUCCEEDED",
        "ACCEPTED",
        "READY",
    ]
    replay = create(api, customer, shop, "view")
    assert replay.status_code == 200 and replay.json() == current


def test_evaluator_default_destination_and_replay_keep_original_pins(api):
    u, shop, _, _ = setup(api)
    auth = headers(u) | {"Idempotency-Key": "fallback"}
    body = dict(restaurant_id=shop["id"], total=25)
    first = api.post("/api/orders", json=body, headers=auth)
    assert first.status_code == 201 and first.json()["delivery"] == near
    with db() as c:
        c.execute("UPDATE actors SET lat=NULL WHERE id=%s", (shop["id"],))
    replay = api.post("/api/orders", json=body, headers=auth)
    assert replay.status_code == 200 and replay.json() == first.json()
    changed = api.post("/api/orders", json=body | {"total": 30}, headers=auth)
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert create(api, u, shop).json()["error"]["code"] == "PICKUP_NOT_SET"


def test_concurrent_ready_publishes_one_job_and_event(api, monkeypatch):
    customer, shop, _, _ = setup(api)
    order = create(api, customer, shop).json()
    assert api.post("/api/payments/webhook", **sign(order)).is_success
    assert status(api, shop, order, "ACCEPTED").is_success
    published = []
    monkeypatch.setattr(dispatch, "publish", lambda oid, due: published.append((oid, due)))
    replies = race(lambda _: status(api, shop, order, "READY"), 16)
    assert sorted(r.status_code for r in replies) == [200] + [409] * 15
    with db() as c:
        job = one(c, "SELECT order_id,due FROM dispatch_jobs WHERE order_id=%s", order["id"])
        assert published == [(job["order_id"], job["due"])]
        assert (
            one(c, "SELECT count(*) AS n FROM events WHERE order_id=%s AND event='READY'", order["id"])[
                "n"
            ]
            == 1
        )


def test_paid_acceptance_one_winner_and_one_quota_charge_per_attempt(api, monkeypatch):
    customer, shop, _, _ = setup(api)
    _, stranger, _, _ = setup(api)
    order = create(api, customer, shop).json()
    assert api.post("/api/payments/webhook", **sign(order)).is_success
    assert status(api, stranger, order, "ACCEPTED").status_code == 404
    monkeypatch.setitem(limits.BUDGETS, "status", (1, 12))
    replies = race(lambda _: status(api, shop, order, "ACCEPTED"), 12)
    assert sorted(r.status_code for r in replies) == [200] + [409] * 11
    winner = next(r.json() for r in replies if r.is_success)
    assert [e["event"] for e in winner["timeline"]] == ["PLACED", "PAYMENT_SUCCEEDED", "ACCEPTED"]
    other = create(api, customer, shop).json()
    assert api.post("/api/payments/webhook", **sign(other)).is_success
    assert status(api, shop, other, "ACCEPTED").status_code == 429
    view = api.get("/api/orders/" + other["id"], headers=headers(customer)).json()
    assert view["status"] == "PLACED" and len(view["timeline"]) == 2


def test_accept_waiting_for_payment_sees_committed_receipt(api, monkeypatch):
    customer, shop, _, _ = setup(api)
    order = create(api, customer, shop).json()
    signed = sign(order)
    payment = orders.verify(signed["content"], signed["headers"]["X-Signature"])
    checked = Event()
    accept = orders.accept_paid

    def observe(*args):
        result = accept(*args)
        assert result is None
        checked.set()
        return result

    monkeypatch.setattr(orders, "accept_paid", observe)
    with ThreadPoolExecutor(1) as pool:
        with db() as pending:
            # Hold the real receipt and event uncommitted during the first snapshot.
            with monkeypatch.context() as patch:
                patch.setattr(orders, "standalone", lambda sql, *args: one(pending, sql, *args))
                orders.pay(payment)
            response = pool.submit(status, api, shop, order, "ACCEPTED")
            assert checked.wait(5)
        accepted = response.result(timeout=5)
    assert accepted.status_code == 200
    assert [e["event"] for e in accepted.json()["timeline"]] == [
        "PLACED",
        "PAYMENT_SUCCEEDED",
        "ACCEPTED",
    ]


def test_ready_waiting_for_acceptance_includes_committed_event(api, monkeypatch):
    customer, shop, _, _ = setup(api)
    order = create(api, customer, shop).json()
    assert api.post("/api/payments/webhook", **sign(order)).is_success
    missed = Event()
    attempt = orders.ready_if_accepted

    def observe(*args):
        row = attempt(*args)
        assert row is None
        missed.set()
        return row

    monkeypatch.setattr(orders, "ready_if_accepted", observe)
    with ThreadPoolExecutor(1) as pool:
        with db() as pending:
            shop_id = UUID(shop["id"])
            fleet = one(pending, "SELECT fleet FROM actors WHERE id=%s", shop_id)["fleet"]
            kitchen = core.User(shop_id, "restaurant", fleet, 0)
            orders.transition(pending, kitchen, UUID(order["id"]), "ACCEPTED")
            response = pool.submit(status, api, shop, order, "READY")
            assert missed.wait(5)
        reply = response.result(timeout=5)
    assert reply.status_code == 200
    assert [e["event"] for e in reply.json()["timeline"]] == [
        "PLACED",
        "PAYMENT_SUCCEEDED",
        "ACCEPTED",
        "READY",
    ]


def test_checkout_quota_rejects_before_inserting_order(api, monkeypatch):
    customer, shop, _, _ = setup(api)
    monkeypatch.setitem(limits.BUDGETS, "order", (1, 1))
    first = create(api, customer, shop, "first")
    assert first.status_code == 201
    denied = create(api, customer, shop, "second")
    assert denied.status_code == 429 and int(denied.headers["Retry-After"]) > 0
    assert (
        api.post("/api/payments/eval/" + first.json()["id"], headers=headers(customer)).status_code
        == 429
    )
    with db() as c:
        assert one(c, "SELECT count(*) AS n FROM orders WHERE customer_id=%s", customer["id"])["n"] == 1


def test_cancelled_receipt_is_reviewed_once_without_marking_paid(api):
    customer, shop, _, _ = setup(api)
    order = create(api, customer, shop).json()
    assert status(api, customer, order, "CANCELLED").is_success
    url = "/api/payments/webhook"
    assert api.post(url, **sign(order, amount=1)).status_code == 409
    payment = sign(order)
    assert api.post(url, **payment).json()["payment_status"] == "REVIEW"
    assert api.post(url, **payment).status_code == 409
    view = api.get("/api/orders/" + order["id"], headers=headers(customer)).json()
    assert view["payment_status"] == "PENDING"
    assert [e["event"] for e in view["timeline"]] == ["PLACED", "CANCELLED", "PAYMENT_REVIEW"]


def params(c, order):
    return one(
        c,
        """SELECT id, fleet, pickup_lat AS y, pickup_lng AS x FROM orders WHERE id=%s""",
        order["id"],
    ) | dict(r=RADIUS, wide=SURGE_RADIUS)


def test_default_and_detailed_polls_share_budget(api, monkeypatch):
    _, _, (a, b), _ = setup(api)
    monkeypatch.setitem(limits.BUDGETS, "offers", (1, 2))
    path = f"/api/riders/{a['id']}/offers"
    assert offers(api, a) == []
    assert api.get(path + "?details=true", headers=headers(a)).is_success
    denied = api.get(path, headers=headers(a))
    assert denied.status_code == 429 and int(denied.headers["Retry-After"]) > 0
    assert offers(api, b) == []


def test_denied_gps_never_changes_fix(api, monkeypatch):
    _, _, (r,), _ = setup(api, n=1)
    monkeypatch.setitem(limits.BUDGETS, "gps", (1, 1))
    ping(api, r)
    query = "SELECT * FROM locations WHERE rider_id=%s"
    with db() as c:
        old = one(c, query, r["id"])
    denied = api.post(
        f"/api/riders/{r['id']}/location", headers=headers(r), json=near | {"lat": near["lat"] + 0.01}
    )
    assert denied.status_code == 429
    with db() as c:
        assert one(c, query, r["id"]) == old


def test_grouped_pressure_keeps_counts_and_excludes_outside_circle(api):
    u, shop, _, _ = setup(api)
    orders = [ready(api, u, shop) for _ in range(5)]
    with db() as c:
        # Same pickup, two nonempty history bins, one outside the actual radius.
        c.execute("UPDATE orders SET pickup_lat=pickup_lat+0.04 WHERE id=%s", (orders[-1]["id"],))
        c.execute(
            """UPDATE events SET at=date_bin('5 minutes',statement_timestamp(),
              timestamptz '2000-01-01 UTC') - CASE WHEN order_id=%s THEN interval '2 minutes'
              ELSE interval '12 minutes' END
              WHERE event='READY' AND order_id=ANY(%s::uuid[])""",
            (orders[3]["id"], [o["id"] for o in orders]),
        )
        zone = pressure.measure(c, params(c, orders[0]), [])
        assert zone["waiting"] == 4
        assert zone["forecast"] == pressure.forecast({2: 3, 0: 1})


def test_full_and_cooling_riders_pruned_before_ranking(api):
    u, shop, (a, b, d), _ = setup(api, n=3, capacity=1)
    for i, rider in enumerate((a, b, d)):
        ping(api, rider, near | {"lat": near["lat"] + i * 0.001})
    first, second = ready(api, u, shop), ready(api, u, shop)
    for order in (first, second):
        assert dispatch.process(UUID(order["id"]))
    assert offers(api, a)[0]["order_id"] == first["id"]
    assert offers(api, b)[0]["order_id"] == second["id"]
    with db() as c:
        c.execute(
            """UPDATE offers SET state='EXPIRED',expires_at=now()-interval '5 seconds'
                   WHERE order_id=%s""",
            (second["id"],),
        )
        p = params(c, second)
        candidates = pressure.nearby(c, p)
        assert [r["id"] for r in candidates] == [UUID(d["id"])]
        assert pressure.measure(c, p, candidates)["free_slots"] == 1
        # Cooldown is scoped to this order. Other searches can still use b.
        assert {r["id"] for r in pressure.nearby(c, params(c, first))} == {UUID(b["id"]), UUID(d["id"])}


def test_assignment_rollback_restores_job_offer_and_timeline(api):
    u, shop, (r,), _ = setup(api, n=1)
    ping(api, r)
    order = ready(api, u, shop)
    oid = UUID(order["id"])
    assert dispatch.process(oid)
    offer = offers(api, r)[0]
    with pytest.raises(RuntimeError, match="abort"):
        with db() as c:
            assert dispatch.accept(c, UUID(r["id"]), UUID(offer["offer_id"])) == oid
            raise RuntimeError("abort")
    assert offers(api, r) == [offer]
    with db() as c:
        assert one(
            c,
            """SELECT o.id FROM orders o JOIN dispatch_jobs j ON o.id=j.order_id
                   WHERE o.id=%s AND o.rider_id IS NULL
                   AND NOT EXISTS(SELECT FROM assignments WHERE order_id=o.id)
                   AND NOT EXISTS(SELECT FROM events WHERE order_id=o.id AND event='RIDER_ASSIGNED')""",
            oid,
        )
    assert take(api, r, offer).is_success


def test_recent_checkout_probe_expires_without_sliding(monkeypatch):
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(core, "time", SimpleNamespace(monotonic=lambda: clock.now))
    calls = []
    monkeypatch.setattr(core.ConnectionPool, "check_connection", lambda conn: calls.append(clock.now))
    c = SimpleNamespace(closed=False)
    for clock.now in [1.0, 1.25, 1.99, 2.0]:
        core.check_recent(c)
    c.closed = True
    clock.now = 2.1
    core.check_recent(c)
    core.check_recent(SimpleNamespace(closed=False))
    assert calls == [1.0, 2.0, 2.1, 2.1]


def test_gps_repair_rollback_includes_quota_and_fix(api, monkeypatch):
    u, shop, (r,), _ = setup(api, n=1)
    order = ready(api, u, shop)
    monkeypatch.setitem(limits.BUDGETS, "gps", (1, 1))
    with db() as c:
        c.execute(
            "UPDATE dispatch_jobs SET due='infinity',waiting=true WHERE order_id=%s", (order["id"],)
        )

    def fail(*args):
        raise TimeoutError("Lost queue acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(dispatch, "publish", fail)
        failed = api.post(f"/api/riders/{r['id']}/location", json=near, headers=headers(r))
        assert failed.status_code == 503
    with db() as c:
        assert not one(c, "SELECT 1 FROM locations WHERE rider_id=%s", r["id"])
        assert one(c, "SELECT 1 FROM dispatch_jobs WHERE order_id=%s AND NOT isfinite(due)", order["id"])
    accepted = api.post(f"/api/riders/{r['id']}/location", json=near, headers=headers(r))
    assert accepted.is_success and accepted.json()["updated"]
    assert accepted.headers["Server-Timing"].startswith("app;dur=")
    assert float(accepted.headers["Server-Timing"].split("=")[1]) >= 0


def test_repair_fills_only_remaining_room_from_parked_jobs(api, monkeypatch):
    u, shop, (r,), _ = setup(api, n=1)
    first, second, lost = [UUID(ready(api, u, shop)["id"]) for _ in range(3)]
    with db() as c:
        c.execute(
            "UPDATE dispatch_jobs SET waiting=true,due='infinity' WHERE order_id=ANY(%s)",
            ([first, second],),
        )
        c.execute("UPDATE dispatch_jobs SET due=now()-interval '6 seconds' WHERE order_id=%s", (lost,))
    published = []
    monkeypatch.setattr(dispatch, "publish", published.append)
    ping(api, r)
    assert len(published) == 2 and set(published) == {lost, first}
    with db() as c:
        assert one(c, "SELECT 1 FROM dispatch_jobs WHERE order_id=%s AND NOT isfinite(due)", second)


def park(c, *ids):
    c.execute(
        "UPDATE dispatch_jobs SET waiting=true,misses=13,due='infinity' WHERE order_id=ANY(%s)",
        (list(ids),),
    )


def test_remote_ping_repairs_lost_callback_but_leaves_parked_pickups(api, monkeypatch):
    u, shop, (r,), _ = setup(api, n=1)
    first, second, lost = [UUID(ready(api, u, shop)["id"]) for _ in range(3)]
    with db() as c:
        park(c, first, second)
        c.execute("UPDATE dispatch_jobs SET due=now()-interval '6 seconds' WHERE order_id=%s", (lost,))
    published = []
    monkeypatch.setattr(dispatch, "publish", published.append)
    remote = dict(lat=19.076, lng=72.878)
    ping(api, r, remote)
    ping(api, r, remote)
    assert published == [lost]
    with db() as c:
        assert (
            one(
                c,
                """SELECT count(*) n FROM dispatch_jobs WHERE order_id=ANY(%s)
                       AND NOT isfinite(due) AND misses=13""",
                [first, second],
            )["n"]
            == 2
        )
    ping(api, r)
    assert set(published[1:]) == {first, second}


@pytest.mark.parametrize("stale", [False, True])
def test_released_slot_uses_latest_rider_fix_and_skips_distant_older_jobs(api, monkeypatch, stale):
    u, shop, (r,), _ = setup(api, n=1, capacity=1)
    ping(api, r)
    active = ready(api, u, shop)
    assert dispatch.process(UUID(active["id"]))
    assert take(api, r, offers(api, r)[0]).is_success
    assert status(api, r, active, "PICKED_UP").is_success
    old, local = [UUID(ready(api, u, shop)["id"]) for _ in range(2)]
    remote = dict(lat=19.076, lng=72.878)
    with db() as c:
        park(c, old, local)
        c.execute(
            "UPDATE orders SET pickup_lat=%s,pickup_lng=%s WHERE id=%s",
            (remote["lat"], remote["lng"], local),
        )
    published = []
    monkeypatch.setattr(dispatch, "publish", published.append)
    ping(api, r, remote)
    assert not published
    if stale:
        with db() as c:
            c.execute(
                "UPDATE locations SET seen=now()-interval '61 seconds' WHERE rider_id=%s", (r["id"],)
            )
    assert status(api, r, active, "DELIVERED").is_success
    assert published == ([] if stale else [local])
    if stale:
        ping(api, r, remote)
        assert published == [local]


def test_wake_respects_configured_surge_and_exact_circle(api, monkeypatch):
    u, shop, (r,), _ = setup(api, n=1)
    first, second = [UUID(ready(api, u, shop)["id"]) for _ in range(2)]
    with db() as c:
        park(c, first, second)
    published = []
    with monkeypatch.context() as patch:
        patch.setattr(dispatch, "publish", published.append)
        patch.setattr(pressure, "SURGE_ENABLED", False)
        outer = near | {"lat": near["lat"] + (RADIUS + SURGE_RADIUS) / 222640}
        ping(api, r, outer)
        assert not published
        patch.setattr(pressure, "SURGE_ENABLED", True)
        delta = SURGE_RADIUS * 0.8 / 111320
        ping(api, r, dict(lat=near["lat"] + delta, lng=near["lng"] + delta))
        assert not published
        ping(api, r, outer)
        assert set(published) == {first, second}
    assert dispatch.process(first)
    assert offers(api, r)[0]["order_id"] == str(first)
