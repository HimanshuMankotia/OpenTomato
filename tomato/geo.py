from math import asin, cos, radians, sin, sqrt

from .core import require


def require_pickup(lat, lng):
    require(
        lat is not None and lng is not None,
        409,
        "PICKUP_NOT_SET",
        "The restaurant must save a pickup location before checkout.",
    )


def distance(a, b):
    y1, y2 = radians(a["lat"]), radians(b["lat"])
    x = radians(b["lng"] - a["lng"])
    h = sin((y2 - y1) / 2) ** 2 + cos(y1) * cos(y2) * sin(x / 2) ** 2
    return 12742018 * asin(sqrt(min(1, h)))


def pickup(o):
    return {"lat": o["pickup_lat"], "lng": o["pickup_lng"]}


def dest(o):
    return {"lat": o["lat"], "lng": o["lng"]}
