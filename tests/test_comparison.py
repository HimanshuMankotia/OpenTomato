from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

import app
from tomato.comparison import compare, generate, replay
from tomato.routing import Policy


@pytest.mark.parametrize("scenario", ["steady", "opposite", "rush"])
def test_seeded_replay_is_independent_and_reproducible(scenario):
    orders, bases = generate(42, scenario, 48, 12)
    original = deepcopy((orders, bases))
    result = compare(42, scenario)
    for name in ("optimized", "standard"):
        assert replay(orders, bases, name == "optimized", Policy()) == result[name]
        assert (orders, bases) == original
        row = result[name]["metrics"]
        assert row["orders"] == len(orders)
        assert row["duplicate_assignments"] == row["capacity_violations"] == 0
        assert 0 < row["utilization"] <= 100
        assert row["mean_delivery"] > row["mean_wait"]
    assert result["local_only"]["metrics"]["borrowed_trips"] == 0
    assert result["standard"]["metrics"]["shared_routes"] == 0
    assert result["standard"]["metrics"]["borrowed_trips"] == 0
    assert compare(45, scenario)["standard"] != result["standard"]


def test_experiment_limits_and_eval_gate(monkeypatch):
    with TestClient(app.app) as client:
        monkeypatch.setattr(app, "EVAL", False)
        assert client.get("/api/eval/comparison").status_code == 404
        monkeypatch.setattr(app, "EVAL", True)
        calls = []
        monkeypatch.setattr(app, "limit", lambda *args: calls.append(args))
        for invalid in ("seed=-1", "seed=1000000", "scenario=other"):
            assert client.get("/api/eval/comparison?" + invalid).status_code == 422
        assert client.get("/api/eval/comparison").json() == compare()
        assert len(calls) == 1 and calls[0][0] == "comparison"


def test_exact_pool_beats_greedy_without_reusing_an_order():
    from scripts.route_lab import maximum_savings

    # The best single pair (10 m) blocks two complementary 6 m pairs.
    edges = [(-10, 0, 1, 60), (-6, 0, 2, 60), (-6, 1, 3, 60)]
    assert maximum_savings(5, edges) == 12
    assert maximum_savings(5, []) == 0
    with pytest.raises(ValueError):
        maximum_savings(11, edges)


def test_retry_labels_never_include_caller_identifiers():
    from scripts.simulate import operation

    assert operation("orders") == "create_order"
    assert operation("orders/private") == "read_order"
    assert operation("orders/private/status") == "set_status"
    assert operation("payments/webhook") == "payment"
    assert operation("riders/private/location") == "location"
    assert operation("riders/private/offers") == "offers"
    assert operation("riders/private/offers/sensitive/accept") == "accept"
    assert operation("riders/private/unknown") == "other"


def test_heap_matches_full_sort_even_for_equal_distances_and_ineligible_neighbours():
    from random import Random

    from tomato.pressure import nearest_eligible

    rng = Random(63)
    for _ in range(200):
        radius = rng.choice([3000, 6000])
        riders = [
            dict(
                id=i,
                metres=rng.randrange(8) * 1000,
                cooling=rng.choice([True, False]),
                free=rng.randrange(3),
            )
            for i in range(rng.randrange(101))
        ]
        rng.shuffle(riders)
        expected = sorted(
            (r for r in riders if r["metres"] <= radius and not r["cooling"] and r["free"]),
            key=lambda r: (r["metres"], r["id"]),
        )
        assert list(nearest_eligible(riders, radius)) == expected


def test_bitmask_pairing_against_exhaustive_edge_subsets():
    from itertools import combinations
    from random import Random

    from scripts.route_lab import maximum_savings

    rng = Random(72)
    for _ in range(100):
        n = rng.randrange(2, 11)
        pairs = list(combinations(range(n), 2))
        edges = [(-rng.randint(1, 9000), i, j, 0) for i, j in rng.sample(pairs, min(len(pairs), 9))]
        best = 0
        for length in range(1, n // 2 + 1):
            for matching in combinations(edges, length):
                nodes = {index for edge in matching for index in edge[1:3]}
                if len(nodes) == 2 * length:
                    best = max(best, -sum(e[0] for e in matching))
        assert maximum_savings(n, edges) == best
