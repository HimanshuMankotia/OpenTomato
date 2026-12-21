import os
from math import asin, cos, radians, sin, sqrt

from .core import SPEED


def distance(a, b):
    y1, y2 = radians(a["lat"]), radians(b["lat"])
    x = radians(b["lng"] - a["lng"])
    h = sin((y2 - y1) / 2) ** 2 + cos(y1) * cos(y2) * sin(x / 2) ** 2
    return 12742018 * asin(sqrt(min(1, h)))


def pickup(o):
    return {"lat": o["pickup_lat"], "lng": o["pickup_lng"]}


def dest(o):
    return {"lat": o["lat"], "lng": o["lng"]}


def batch_plan(first, other):
    """Shared pickup. Compare the two drop sequences and bound the worst detour."""
    if first["restaurant_id"] != other["restaurant_id"] or "PICKED_UP" in (
        first["status"],
        other["status"],
    ):
        return None
    shop = pickup(first)
    a, b, ab = distance(shop, first), distance(shop, other), distance(first, other)
    lead, tail = (first, other) if (a, str(first["id"])) < (b, str(other["id"])) else (other, first)
    extra = max(0, min(a, b) + ab - max(a, b))
    if extra / SPEED + 60 > int(os.getenv("MAX_DETOUR_SECONDS", "300")):
        return None
    return [lead["id"], tail["id"]]
