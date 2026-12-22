"""Compare feasible two-order routes using the same travel model as tracking."""

import math
import os
from dataclasses import dataclass
from itertools import permutations

from .core import SPEED
from .geo import distance, pickup

HANDOFF = 60
PATH_FACTOR = 1.25


@dataclass(frozen=True)
class Policy:
    min_saving: float = float(os.getenv("MIN_BATCH_SAVING_PCT", "10"))
    max_delay: int = int(os.getenv("MAX_DETOUR_SECONDS", "180"))
    max_pickup_gap: int = int(os.getenv("MAX_PICKUP_GAP_METERS", "1000"))
    multi_pickup: bool = os.getenv("ENABLE_MULTI_PICKUP", "false").lower() in ("1", "true")
    enabled: bool = os.getenv("ENABLE_BATCHING", "true").lower() in ("1", "true")


def travel(metres, speed=None):
    return metres * PATH_FACTOR / max(2, speed or SPEED)


def length(points):
    return sum(distance(a, b) for a, b in zip(points, points[1:]))


def evaluate(first, second, rider, policy=Policy()):
    """Return a private route or explain why these orders should stay independent.

    Compare delivery kilometres from the first pickup, without credit for avoiding
    a second rider's approach. Compare each ETA from the same live rider fix.
    """
    if not policy.enabled:
        return None, "DISABLED"
    orders = (first, second)
    if any(o["status"] != "READY" or not o["paid"] for o in orders):
        return None, "NOT_READY"
    if first["fleet"] != second["fleet"] or first["id"] == second["id"]:
        return None, "INVALID_PAIR"
    a, b = map(pickup, orders)
    same = first["restaurant_id"] == second["restaurant_id"]
    if not same and not policy.multi_pickup:
        return None, "SEPARATE_SHOPS"
    if distance(a, b) > policy.max_pickup_gap:
        return None, "PICKUPS_TOO_FAR"
    separate = distance(a, first) + distance(b, second)
    if not separate:
        return None, "NO_SAVING"
    speed = rider.get("speed")
    direct = {o["id"]: travel(length([rider, pickup(o), o]), speed) + 2 * HANDOFF for o in orders}
    best = None
    reason = "LOW_SAVING"
    # The two non-overlapping (pickup, drop, pickup, drop) permutations are
    # independent jobs. Of the four shared routes, two coincide at one shop.
    for shops in ((first,),) if same else permutations(orders):
        pickups = list(map(pickup, shops))
        approach = distance(rider, pickups[0])
        for lead, tail in permutations(orders):
            to_lead = length([*pickups, lead])
            combined = to_lead + distance(lead, tail)
            saving = 100 * (1 - combined / separate)
            if saving <= 0 or saving < policy.min_saving:
                continue
            lead_eta = travel(approach + to_lead, speed) + HANDOFF * (len(shops) + 1)
            tail_eta = travel(approach + combined, speed) + HANDOFF * (len(shops) + 2)
            # Round sub-microsecond cancellation noise before the conservative ceiling.
            extra = max(0, lead_eta - direct[lead["id"]], tail_eta - direct[tail["id"]])
            delay = math.ceil(round(extra, 6))
            if delay > policy.max_delay:
                reason = "DETOUR_LIMIT"
                continue
            drops = [str(lead["id"]), str(tail["id"])]
            picks = [str(o["id"]) for o in shops]
            score = (approach + combined, delay, drops, picks)
            if best is None or score < best[0]:
                best = (
                    score,
                    dict(
                        pickups=picks,
                        drops=drops,
                        separate_m=round(separate, 2),
                        combined_m=round(combined, 2),
                        saving_pct=round(saving, 2),
                        extra_seconds=delay,
                    ),
                )
    return (best[1], "COMPATIBLE_BATCH") if best else (None, reason)


def remaining(o, partner, plan):
    """Consume actual pickups and completed stops without reranking on every fix."""
    if not partner:
        return ([pickup(o)] if o["status"] == "READY" else []) + [o], None
    both = {str(row["id"]): row for row in (o, partner)}
    stops = [pickup(both[k]) for k in plan["pickups"] if both[k]["status"] == "READY"]
    if len(plan["pickups"]) == 1:
        # Two confirmations at one counter count as a single visit.
        stops = [pickup(o)] if all(x["status"] == "READY" for x in both.values()) else []
    number = plan["drops"].index(str(o["id"])) + 1
    return stops + [both[k] for k in plan["drops"][:number]], number
