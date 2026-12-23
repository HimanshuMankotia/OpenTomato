"""On-demand, read-only staffing advice. Never balance supply by moving assigned orders."""

import math
from heapq import nsmallest

from .core import RADIUS, SURGE_RADIUS
from .pressure import measure, nearby
from .routing import travel


def gap(zone):
    predicted = zone["forecast"]
    expected = math.ceil(predicted["next_5m"]) if predicted else 0
    return zone["waiting"] + expected - zone["free_slots"]


def lendable(zone, capacity, reserve=1):
    if not zone["forecast"]:
        return False
    # Allow for the most recent absolute forecast error before releasing any slots.
    buffer = reserve + math.ceil(zone["forecast"]["last_absolute_error"])
    return -gap(zone) >= capacity + buffer


def recommend(c, order):
    params = dict(
        y=order["pickup_lat"],
        x=order["pickup_lng"],
        id=order["id"],
        fleet=order["fleet"],
        r=RADIUS,
        wide=SURGE_RADIUS,
    )
    candidates = nearby(c, params)
    target = measure(c, params, candidates)
    missing = gap(target)
    state = (
        "SHORTAGE"
        if target["waiting"] > target["free_slots"]
        else "DEVELOPING"
        if missing > 0
        else "COVERED"
    )
    result = dict(
        target=target,
        outlook=state,
        projected_shortfall=max(0, missing),
        suggestion=None,
        advisory_only=True,
    )
    if missing <= 0:
        return result
    # Bound the admin query. Each donor needs an independent local measurement.
    donors = nsmallest(
        3,
        (
            r
            for r in candidates
            if r["metres"] > RADIUS and not r["cooling"] and r["free"] == r["capacity"]
        ),
        key=lambda r: (r["metres"], r["id"]),
    )
    common = {i["id"] for i in candidates if i["metres"] <= RADIUS}
    for r in donors:
        origin = params | dict(y=r["lat"], x=r["lng"], wide=RADIUS)
        local = nearby(c, origin)
        # Don't count shared border riders as both donor and recipient supply.
        source = measure(c, origin, [i for i in local if i["id"] not in common])
        if lendable(source, r["capacity"]):
            result["suggestion"] = dict(
                rider_id=r["id"],
                travel_seconds=math.ceil(travel(r["metres"])),
                origin=source,
                slots_after=source["free_slots"] - r["capacity"],
            )
            break
    return result
