"""Seeded, offline comparison. Never inserts orders or holds a live dispatch job."""

import argparse
import math
import random
from functools import cache
from itertools import combinations

from tomato.geo import distance
from tomato.routing import HANDOFF, Policy, evaluate, travel


def maximum_savings(size, edges):
    """Exact maximum-weight disjoint pairs for a single small group of ready orders."""
    if not 0 <= size <= 10:
        raise ValueError("Exact matching is limited to 10 orders")
    weights = [[0] * size for _ in range(size)]
    compatible = [0] * size
    for cost, i, j, _ in edges:
        # The route evaluator rounds each distance to the nearest centimetre.
        i, j = sorted((i, j))
        if not 0 <= i < j < size:
            raise ValueError("Invalid pair")
        weights[i][j] = max(weights[i][j], round(-cost * 100))
        compatible[i] |= 1 << j

    @cache
    def solve(mask):
        if mask == 0:
            return 0
        first = mask & -mask
        i = first.bit_length() - 1
        rest = mask ^ first
        best = solve(rest)  # This order can travel alone.
        candidates = compatible[i] & rest
        while candidates:
            partner = candidates & -candidates
            j = partner.bit_length() - 1
            best = max(best, weights[i][j] + solve(rest ^ partner))
            candidates ^= partner
        return best

    return solve((1 << size) - 1) / 100


def experiment(seed, runs, group_size):
    rng = random.Random(seed)
    shop = dict(lat=0, lng=0)
    policy = Policy()
    baseline = blind = fixed = best = exact = 0.0
    violations = accepted = 0
    worst = 0
    for _ in range(runs * (300 // group_size)):
        orders = []
        for i in range(group_size):
            angle = rng.uniform(0, 2 * math.pi)
            radius = rng.uniform(1000, 5000) / 111195
            orders.append(
                dict(
                    id=i,
                    fleet=1,
                    restaurant_id=1,
                    status="READY",
                    paid=True,
                    pickup_lat=0,
                    pickup_lng=0,
                    lat=radius * math.cos(angle),
                    lng=radius * math.sin(angle),
                )
            )
        direct = [distance(shop, o) for o in orders]
        baseline += sum(direct)
        fixed += sum(direct)
        best += sum(direct)
        edges = []
        for i, j in combinations(range(group_size), 2):
            plan, _ = evaluate(orders[i], orders[j], shop, policy)
            if plan:
                saving = plan["separate_m"] - plan["combined_m"]
                edges.append((-saving, i, j, plan["extra_seconds"]))
            if i % 2 == 0 and j == i + 1:
                length = min(direct[i], direct[j]) + distance(orders[i], orders[j])
                blind += length
                violations += travel(length - max(direct[i], direct[j])) + HANDOFF > policy.max_delay
                if plan:
                    fixed -= saving
        # Production never waits to form a comparison group.
        exact += sum(direct) - maximum_savings(group_size, edges)
        used = set()
        for cost, i, j, delay in sorted(edges):
            if i not in used and j not in used:
                used.update((i, j))
                best += cost
                accepted += 1
                worst = max(worst, delay)
    for label, metres in (
        ("separate", baseline),
        ("blind", blind),
        ("guarded consecutive", fixed),
        ("greedy pool", best),
        ("exact pool", exact),
    ):
        print(
            f"{label:22} {metres / runs / 1000:8.2f} km/run  {100 * (1 - metres / baseline):6.2f}% saved"
        )
    print("blind delay violations", violations, "greedy pairs", accepted, "worst extra seconds", worst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--group-size", type=int, default=10, choices=[2, 4, 6, 10])
    opts = parser.parse_args()
    if opts.runs < 1:
        parser.error("Choose at least one run")
    experiment(opts.seed, opts.runs, opts.group_size)
