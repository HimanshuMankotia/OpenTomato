import math
from dataclasses import replace

import pytest

from tomato import pressure
from tomato.core import RADIUS, SURGE_RADIUS
from tomato.routing import Policy, evaluate, remaining

shop = dict(lat=0, lng=0)
policy = Policy(enabled=True, multi_pickup=False, min_saving=10, max_delay=180, max_pickup_gap=1000)


def order(i, lng, pickup=0):
    return dict(
        id=i,
        fleet=1,
        status="READY",
        paid=True,
        restaurant_id=1,
        pickup_lat=0,
        pickup_lng=pickup,
        lat=0,
        lng=lng,
    )


def test_compatible_and_opposing_destinations_in_both_directions():
    for i in range(1, 101):
        near = order("a", i / 2500)
        far = order("b", i / 1800)
        plan, _ = evaluate(near, far, shop, policy)
        assert plan["drops"] == ["a", "b"]
        assert plan["extra_seconds"] == 60
        assert plan["combined_m"] < plan["separate_m"]
        assert evaluate(far, near, shop, policy)[0]["drops"] == plan["drops"]
        assert evaluate(near, far | {"lng": -far["lng"]}, shop, policy)[0] is None


def test_guardrails_and_zero_distance():
    a, b = order("a", 0.01), order("b", 0.02)
    assert evaluate(a, b, shop, replace(policy, max_delay=60))[0]
    assert evaluate(a, b, shop, replace(policy, max_delay=59))[1] == "DETOUR_LIMIT"
    assert evaluate(a, b, shop, replace(policy, min_saving=34))[1] == "LOW_SAVING"
    assert evaluate(a, b, shop, replace(policy, enabled=False))[0] is None
    assert evaluate(a, b | {"status": "PICKED_UP"}, shop, policy)[0] is None
    assert evaluate(a, b | {"paid": False}, shop, policy)[0] is None
    assert evaluate(order("a", 0), order("b", 0), shop, policy)[1] == "NO_SAVING"
    a = order("a", 0.02)
    diagonal = order("b", 0.028) | {"lat": 0.024}
    assert evaluate(a, diagonal, shop, policy)[1] == "DETOUR_LIMIT"
    assert evaluate(a, diagonal, shop | {"speed": 14}, policy)[0]


def test_multiple_pickups_and_remaining_route():
    a, b = order("a", 0.02), order("b", 0.03, 0.001) | {"restaurant_id": 2}
    assert evaluate(a, b, shop, policy)[1] == "SEPARATE_SHOPS"
    enabled = replace(policy, multi_pickup=True)
    plan, _ = evaluate(b, a, shop, enabled)
    assert plan["pickups"] == ["a", "b"] and plan["drops"] == ["a", "b"]
    assert remaining(b, a, plan)[1] == 2
    stops, number = remaining(a | {"status": "PICKED_UP"}, b, plan)
    assert number == 1 and stops[0]["lng"] == 0.001 and len(stops) == 2
    assert evaluate(a, b | {"pickup_lng": 0.02}, shop, enabled)[1] == "PICKUPS_TOO_FAR"


@pytest.mark.parametrize(
    "n,free,level,expanded",
    [
        (0, 0, "NORMAL", False),
        (1, 0, "CRITICAL", False),
        (2, 0, "CRITICAL", True),
        (2, 2, "NORMAL", False),
        (3, 2, "BUSY", True),
        (4, 2, "SURGE", True),
    ],
)
def test_pressure(n, free, level, expanded):
    result = pressure.pressure(n, free)
    assert result["level"] == level and result["expanded"] is expanded
    assert result["radius_m"] == (SURGE_RADIUS if expanded else RADIUS)
    assert (result["ratio"] is None) == (not free)


def test_new_zone_has_no_forecast_and_missing_intervals_count_as_zero():
    assert pressure.forecast({1: 3}) is None
    prediction = pressure.forecast({2: 5, 0: 1})
    assert math.isclose(prediction["next_5m"], 2.2)
    assert prediction["last_absolute_error"] == 2
    assert not pressure.pressure(1, 1, prediction)["expanded"]
