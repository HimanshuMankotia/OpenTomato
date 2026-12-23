"""Regression tests for query folding, eligibility pruning and grouped demand."""

from uuid import UUID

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
    take,
)

from tomato import dispatch, limits, pressure
from tomato.core import RADIUS, SURGE_RADIUS, db, one

api = test_delivery.api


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
