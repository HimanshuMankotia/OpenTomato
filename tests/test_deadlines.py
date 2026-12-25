"""Event clocks, active custody and customer projections against isolated PostgreSQL."""

from contextlib import contextmanager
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

from tomato import dispatch
from tomato.core import db, one, token
from tomato.dispatch import process

api = test_delivery.api


def test_second_reservation_never_waits_on_first_order_foreign_key(api, monkeypatch):
    u, shop, (r,), other = setup(api, n=1)
    ping(api, r)
    first, second = ready(api, u, shop), ready(api, other, shop)
    assert process(UUID(first["id"]))

    @contextmanager
    def bounded_worker():
        with db() as c:
            c.execute("SET LOCAL lock_timeout='500ms'")
            yield c

    # Reproduce the lock held by an in-flight first acceptance. Previously
    # inserting the proposed link would block on a foreign key check here.
    with db() as owner, monkeypatch.context() as patch:
        one(owner, "SELECT id FROM orders WHERE id=%s FOR UPDATE", first["id"])
        patch.setattr(dispatch, "db", bounded_worker)
        assert process(UUID(second["id"]))
        row = one(owner, "SELECT batch_with, decision FROM offers WHERE order_id=%s", second["id"])
        assert row["batch_with"] is None
        assert row["decision"]["proposal_reason"] == "PARTNER_UNAVAILABLE"
        assert row["decision"]["free_before"] == 1
    first_offer, second_offer = offers(api, r)
    assert take(api, r, first_offer).is_success
    assert take(api, r, second_offer).json()["batch"]


def pair(api):
    u, shop, (r,), other = setup(api, n=1)
    ping(api, r)
    first, second = ready(api, u, shop), ready(api, other, shop)
    assert process(UUID(first["id"]))
    assert take(api, r, offers(api, r)[0]).is_success
    return (first, u), (second, other), r


def explanation(api, item):
    order, actor = item
    return api.get(f"/api/orders/{order['id']}/dispatch", headers=headers(actor)).json()


def support(api, item):
    order, actor = item
    return api.post(
        "/api/support/ask",
        headers=headers(actor),
        json={"order_id": order["id"], "question": "Why is my rider taking longer?"},
    ).json()


def test_confirmed_margins_follow_only_the_requested_assigned_order(api):
    a, b, r = pair(api)
    assert process(UUID(b[0]["id"]))
    assert explanation(api, (a[0], r))["route"] is None
    assert take(api, r, offers(api, r)[0]).is_success
    with db() as c:
        plan = one(c, "SELECT decision FROM offers WHERE order_id=%s", b[0]["id"])["decision"]["route"]
    for current, partner in [(a, b), (b, a)]:
        route = explanation(api, (current[0], r))["route"]
        record = plan["timing"][current[0]["id"]]
        assert route["at_confirmation"] == {
            "required_slack_seconds": plan["required_slack_seconds"],
            "eta_seconds": record["eta_seconds"],
            "freshness_slack_seconds": record["freshness_slack_seconds"],
            "promise_slack_seconds": record["promise_slack_seconds"],
        }
        assert partner[0]["id"] not in str(route)
        assert "at_confirmation" not in explanation(api, current)["route"]
        assert (
            api.get(f"/api/orders/{current[0]['id']}/dispatch", headers=headers(partner[1])).status_code
            == 404
        )


@pytest.mark.parametrize("after_offer", [True, False])
@pytest.mark.parametrize("member", [0, 1])
@pytest.mark.parametrize("reason", ["FRESHNESS_LIMIT", "PROMISE_LIMIT"])
def test_recheck_real_event_clocks_without_losing_independent_slots(api, after_offer, member, reason):
    first, second, r = pair(api)
    oid = UUID(second[0]["id"])
    if after_offer:
        assert process(oid)
    victim = (first, second)[member][0]["id"]
    with db() as c:
        if reason == "FRESHNESS_LIMIT":
            c.execute(
                """UPDATE events SET at=at-interval '29 minutes'
                         WHERE order_id=%s AND event IN ('PLACED','ACCEPTED','READY')""",
                (victim,),
            )
        else:
            c.execute(
                """UPDATE events SET at=at-interval '39 minutes'
                         WHERE order_id=%s AND event='PLACED'""",
                (victim,),
            )
    if not after_offer:
        assert process(oid)
    with db() as c:
        proposal = one(c, "SELECT decision FROM offers WHERE order_id=%s", oid)["decision"]
        assert proposal["proposal_reason"] == ("COMPATIBLE_BATCH" if after_offer else reason)
    assert take(api, r, offers(api, r)[0]).is_success
    decision = explanation(api, second)
    assert decision["decision"] == reason and decision["route"] is None
    assert explanation(api, first)["route"] is None
    assert "stop before yours" not in support(api, second)["answer"]
    with db() as c:
        count = one(
            c,
            """SELECT count(DISTINCT slot) n FROM offers
                     WHERE rider_id=%s AND state='ACCEPTED' AND batch_with IS NULL""",
            r["id"],
        )
        assert count["n"] == 2


@pytest.mark.parametrize("lead_index", [0, 1])
def test_private_extra_estimate_only_while_earlier_stop_is_confirmed(api, lead_index):
    a, b, r = pair(api)
    lead, tail = (a, b) if lead_index == 0 else (b, a)
    with db() as c:
        c.execute("UPDATE orders SET lng=77.5973 WHERE id=%s", (lead[0]["id"],))
    assert process(UUID(b[0]["id"]))
    assert explanation(api, a)["route"] is None
    assert "stop before yours" not in support(api, tail)["answer"]
    assert take(api, r, offers(api, r)[0]).is_success
    assert explanation(api, lead)["route"] == {"earlier_stop": False, "extra_seconds": 0}
    assert "stop before yours" not in support(api, lead)["answer"]
    detail = explanation(api, tail)
    assert detail["route"] == {"earlier_stop": True, "extra_seconds": 60}
    reply = support(api, tail)
    assert "stop before yours" in reply["answer"] and "1 extra min" in reply["answer"]
    for payload in (
        detail,
        reply,
        api.get("/api/orders/" + tail[0]["id"], headers=headers(tail[1])).json(),
    ):
        for private in (
            lead[0]["id"],
            lead[1]["id"],
            "77.5973",
            "promise_slack",
            "freshness_slack",
            "pickups",
            "drops",
        ):
            assert private not in str(payload)
    # Two orders require two custody confirmations, even at the same shop.
    assert status(api, r, lead[0], "PICKED_UP").is_success
    assert explanation(api, tail)["route"]["extra_seconds"] == 60
    assert status(api, r, tail[0], "PICKED_UP").is_success
    with db() as c:
        c.execute("UPDATE locations SET seen=now()-interval '61 seconds' WHERE rider_id=%s", (r["id"],))
    assert explanation(api, tail)["route"] == {"earlier_stop": True, "extra_seconds": None}
    stale = support(api, tail)
    assert stale["delay_reason"] == "RIDER_OFFLINE" and stale["eta_seconds"] is None
    assert "extra min" not in stale["answer"]
    ping(api, r, near | {"lng": 77.598})
    assert explanation(api, tail)["route"]["extra_seconds"] > 60
    assert status(api, r, lead[0], "DELIVERED").is_success
    assert explanation(api, tail)["route"] is None
    assert "stop before yours" not in support(api, tail)["answer"]


def test_cancelled_first_order_cannot_become_a_stop_on_pending_acceptance(api):
    first, second, r = pair(api)
    assert process(UUID(second[0]["id"]))
    assert status(api, {"token": token(uuid4(), "admin", uuid4())}, first[0], "CANCELLED").is_success
    assert take(api, r, offers(api, r)[0]).is_success
    assert explanation(api, second)["route"] is None
    assert "stop before yours" not in support(api, second)["answer"]
