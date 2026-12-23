"""Deterministic dispatch experiment. No database, broker, GPS or live assignments."""

import argparse
import json
import math
import random
from collections import Counter
from statistics import mean

from .core import RADIUS
from .geo import distance
from .pressure import pressure
from .routing import HANDOFF, Policy, evaluate, length, travel

SHOP = dict(lat=0.0, lng=0.0)
SCENARIOS = ("rush", "steady", "opposite")


def point(metres, angle):
    return dict(lat=metres * math.sin(angle) / 111195, lng=metres * math.cos(angle) / 111195)


def generate(seed, scenario, n, riders):
    rng = random.Random(seed)
    # A single kitchen with a small local fleet and an adjacent staging area.
    local = max(1, math.ceil(0.7 * riders))
    bases = [
        point(rng.uniform(100, 750) if i < local else rng.uniform(3300, 4900), rng.random() * math.tau)
        for i in range(riders)
    ]
    orders = []
    for i in range(n):
        wave = i // max(2, riders // 2)
        ready = i * 80 if scenario == "steady" else wave * 105
        angle = rng.random() * math.tau
        if scenario == "rush":
            angle = rng.choice((0, 2, 4)) + rng.uniform(-0.17, 0.17)
        if scenario == "opposite":
            angle = (i % 2) * math.pi
            ready = (i // 2) * 125
        radius = rng.uniform(750, 2900)
        orders.append(
            dict(
                id=str(i),
                fleet=1,
                restaurant_id=1,
                paid=True,
                status="READY",
                pickup_lat=0.0,
                pickup_lng=0.0,
                ready=ready,
                prep_minutes=10,
                prep_seconds=rng.randint(480, 780),
                **point(radius, angle),
            )
        )
    return orders, bases


def surplus_riders(free_riders, expected_orders, reserve, capacity):
    """How many whole riders could leave without using the neighbour's reserve?"""
    if expected_orders is None:
        return 0
    return max(0, free_riders - math.ceil((math.ceil(expected_orders) + reserve) / capacity))


def replay(orders, bases, optimized, policy, *, expand=True):
    # Each policy owns an independent clock, fleet availability and set of unserved orders.
    free_at = [0.0] * len(bases)
    distances = [distance(p, SHOP) for p in bases]
    ranking = sorted(range(len(bases)), key=lambda i: (distances[i], i))
    local = {i for i in ranking if distances[i] <= RADIUS}
    waiting, assigned, reasons = [], Counter(), Counter()
    delays, durations, routes = [], [], []
    elapsed = driven = busy = 0.0
    cursor = late = over_capacity = remote = 0
    trace = []
    while cursor < len(orders) or waiting:
        while cursor < len(orders) and orders[cursor]["ready"] <= elapsed:
            waiting.append(orders[cursor])
            cursor += 1
        idle = [i for i in ranking if free_at[i] <= elapsed]
        supply = sum(2 for i in idle if i in local)
        zone = pressure(len(waiting), supply)
        # Simulated neighbouring area with its own demand and protected slots.
        # Its expected demand is part of the scenario, not a live forecast.
        adjacent = sum(i not in local for i in idle)
        can_lend = surplus_riders(adjacent, expected_orders=1, reserve=1, capacity=2)
        eligible = [
            i
            for i in idle
            if i in local
            or (
                optimized
                and expand
                and can_lend
                and zone["expanded"]
                and distances[i] <= zone["radius_m"]
            )
        ]
        if not waiting or not eligible:
            events = [t for t in free_at if t > elapsed]
            if cursor < len(orders):
                events.append(orders[cursor]["ready"])
            elapsed = min(events)
            continue
        rider = eligible[0]
        base = bases[rider]
        remote += rider not in local
        first = waiting.pop(0)

        def age(o, now=elapsed):
            seconds = now - o["ready"]
            return o | dict(ready_age_seconds=seconds, placed_age_seconds=o["prep_seconds"] + seconds)

        batch = [first]
        if optimized:
            options = []
            for i, candidate in enumerate(waiting[:8]):
                plan, why = evaluate(age(first), age(candidate), base, policy)
                reasons[why] += 1
                if plan:
                    options.append(
                        (plan["combined_m"] - plan["separate_m"], plan["extra_seconds"], i, plan)
                    )
            if options:
                _, _, i, plan = min(options)
                batch.append(waiting.pop(i))
                batch.sort(key=lambda order: plan["drops"].index(order["id"]))
        over_capacity += len(batch) > 2
        if len(trace) < 12:
            trace.append(
                dict(
                    at=round(elapsed),
                    rider=rider,
                    waiting=zone["waiting"],
                    free_slots=supply,
                    orders=[o["id"] for o in batch],
                    zone=zone["level"],
                    remote=rider not in local,
                )
            )
        # Delivery ETA includes approach, pickup and each drop. Return to the
        # same base before taking more work, under both policies.
        for stop, o in enumerate(batch, 1):
            assigned[o["id"]] += 1
            delay = elapsed - o["ready"]
            eta = travel(length([base, SHOP, *batch[:stop]])) + HANDOFF * (stop + 1)
            delays.append(delay)
            durations.append(delay + eta)
            late += delay + eta > min(
                policy.freshness_seconds,
                o["prep_minutes"] * 60 + policy.delivery_seconds - o["prep_seconds"],
            )
        trip = length([base, SHOP, *batch, base])
        work = travel(trip) + HANDOFF * (len(batch) + 1)
        free_at[rider] = elapsed + work
        busy += work
        driven += trip
        routes.append(len(batch))
    n = len(orders)

    def minutes(value):
        return round(value / 60, 2)

    return dict(
        metrics=dict(
            orders=len(assigned),
            mean_wait=minutes(mean(delays)),
            p95_wait=minutes(sorted(delays)[math.ceil(0.95 * n) - 1]),
            km_per_order=round(driven / 1000 / n, 3),
            mean_delivery=minutes(mean(durations)),
            utilization=round(100 * busy / (len(bases) * max(free_at)), 2),
            orders_per_km=round(n * 1000 / driven, 3),
            deadline_misses=late,
            duplicate_assignments=sum(max(0, count - 1) for count in assigned.values()),
            capacity_violations=over_capacity,
            shared_routes=routes.count(2),
            borrowed_trips=remote,
        ),
        trace=trace,
        candidate_checks=dict(reasons),
    )


def compare(seed=42, scenario="rush", n=48, riders=12):
    orders, bases = generate(seed, scenario, n, riders)
    policy = Policy()
    if min(distance(base, SHOP) for base in bases) > RADIUS:
        raise ValueError("No local supply for this radius")
    return dict(
        seed=seed,
        scenario=scenario,
        orders=n,
        riders=riders,
        standard=replay(orders, bases, False, policy),
        local_only=replay(orders, bases, True, policy, expand=False),
        optimized=replay(orders, bases, True, policy),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--scenario", choices=SCENARIOS, default="rush")
    parser.add_argument("--large", action="store_true")
    parser.add_argument(
        "--runs", type=int, default=1, help="Replay consecutive seeds, starting at --seed"
    )
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    size = (300, 100) if args.large else (48, 12)
    policies = ("standard", "local_only", "optimized")
    samples = {k: [] for k in policies}
    for seed in range(args.seed, args.seed + args.runs):
        result = compare(seed, args.scenario, *size)
        for k in policies:
            samples[k].append(result[k]["metrics"])
    output = {}
    for k, rows in samples.items():
        output[k] = {key: round(mean(r[key] for r in rows), 4) for key in rows[0]}
        output[k]["runs_with_more_distance_than_standard"] = sum(
            row["km_per_order"] > base["km_per_order"] for row, base in zip(rows, samples["standard"])
        )
    print(json.dumps(output, indent=2))
