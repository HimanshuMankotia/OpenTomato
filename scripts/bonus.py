"""Verify surge, paired stops, deadlines and throttling on isolated evaluation fleets."""

import argparse
import time
from uuid import uuid4

import httpx


def run(url, lat, lng):
    api = httpx.Client(base_url=url.rstrip("/") + "/api/", timeout=25)

    def call(path, actor=None, body=None, key=None, expect=200):
        headers = {"Authorization": "Bearer " + actor["token"]} if actor else {}
        if key:
            headers["Idempotency-Key"] = key
        res = api.request("GET" if body is None else "POST", path, headers=headers, json=body)
        assert res.status_code == expect, (path, res.status_code, res.text[:160])
        return res.json()

    def fleet():
        group = call(
            "eval/actors",
            body=dict(
                riders=1, customers=1, restaurants=1, rider_capacity=2, near=dict(lat=lat, lng=lng)
            ),
        )
        u, shop, r = (group[k][0] for k in ("customers", "restaurants", "riders"))
        return u, shop, r, f"riders/{r['id']}"

    def ready(offset, prep=20):
        o = call(
            "orders",
            u,
            dict(
                restaurant_id=shop["id"],
                delivery=dict(lat=lat + offset, lng=lng),
                total=31,
                prep_minutes=prep,
            ),
            str(uuid4()),
            201,
        )
        oid = o["id"]
        call(f"payments/eval/{oid}", u, {})
        for state in ("ACCEPTED", "READY"):
            call(f"orders/{oid}/status", shop, dict(status=state))
        return oid

    def accept(oid, surge):
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            detailed = call(path + "/offers?details=true", r)["offers"]
            offer = next((x for x in detailed if x["order_id"] == oid), None)
            if offer:
                if surge:
                    assert offer["distance_m"] > 3000 and offer["surge"]
                print("Offer distance", offer["distance_m"], "surge", offer["surge"])
                return call(path + "/offers/" + offer["offer_id"] + "/accept", r, {})
            time.sleep(0.5)
        raise RuntimeError("No matching offer")

    u, shop, r, path = fleet()
    call(path + "/location", r, dict(lat=lat + 0.04, lng=lng))
    a = ready(0.005)
    assert not call(path + "/offers", r)["offers"]
    b = ready(0.008)
    # Either order may be offered first when the second raises demand.
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        offers = call(path + "/offers", r)["offers"]
        if offers:
            break
        time.sleep(0.5)
    assert offers
    first = offers[0]["order_id"]
    accept(first, True)
    call(path + "/location", r, dict(lat=lat + 0.001, lng=lng))
    accept(a if first == b else b, False)
    views = [call("orders/" + oid, u) for oid in (a, b)]
    assert [v["stop_number"] for v in views] == [1, 2]
    assert all(v["batch"] and v["rider_id"] == r["id"] for v in views)
    customer_routes = [call(f"orders/{oid}/dispatch", u)["route"] for oid in (a, b)]
    assert [route["earlier_stop"] for route in customer_routes] == [False, True]
    assert all(set(route) == {"earlier_stop", "extra_seconds"} for route in customer_routes)
    assert customer_routes[0]["extra_seconds"] == 0 < customer_routes[1]["extra_seconds"]
    for oid in (a, b):
        reply = call("support/ask", u, dict(order_id=oid, question="Where is my order?"))
        assert ("stop before yours" in reply["answer"]) == (oid == b)
    print("Verified private ETA deltas and confirmed earlier stop in support")
    evidence = [call(f"orders/{oid}/dispatch", r) for oid in (a, b)]
    for d in evidence:
        assert d["decision"] == "COMPATIBLE_BATCH"
        assert d["route"]["combined_m"] < d["route"]["separate_m"]
        assert d["route"]["extra_seconds"] <= 180
    assert any(d["zone"]["expanded"] and d["zone"]["free_slots"] == 0 for d in evidence)
    print("First search", evidence[0 if first == a else 1]["zone"], "route", evidence[0]["route"])
    for oid in (a, b):
        call(f"orders/{oid}/status", r, dict(status="PICKED_UP"))
    call(f"orders/{a}/status", r, dict(status="DELIVERED"))
    # A slow network can replenish a token before the 16th request.
    for i in range(30):
        reply = api.post(
            "support/ask",
            headers={"Authorization": "Bearer " + u["token"]},
            json=dict(order_id=a, question="Where is my order?"),
        )
        if reply.status_code == 429:
            assert i + 2 >= 15 and int(reply.headers["Retry-After"]) > 0
            assert reply.json()["error"]["code"] == "RATE_LIMITED"
            break
        assert reply.status_code == 200 and reply.json()["eta_seconds"] == 0
    else:
        raise AssertionError("No rate limit observed")
    call(f"orders/{b}/status", r, dict(status="DELIVERED"))
    assert call(f"orders/{b}", u)["status"] == "DELIVERED"
    print(f"Passed surge, batch, support 429 on request {i + 3} and delivery during throttling")
    # The same-direction pair saves distance, but the first meal cannot fit
    # the target at the default speed. No production timestamps are changed.
    for offset, prep, reason in ((0.08, 20, "FRESHNESS_LIMIT"), (0.05, 1, "PROMISE_LIMIT")):
        u, shop, r, path = fleet()
        call(path + "/location", r, dict(lat=lat, lng=lng))
        first = ready(offset, prep)
        accept(first, False)
        second = ready(offset / 2)
        assert not accept(second, False)["batch"]
        evidence = call(f"orders/{second}/dispatch", u)
        assert evidence["route"] is None and evidence["decision"] == reason
        assert not call("orders/" + first, u)["batch"]
        for oid in (first, second):
            for state in ("PICKED_UP", "DELIVERED"):
                call(f"orders/{oid}/status", r, dict(status=state))
        print("Passed", reason, "with both independent deliveries completed")
    api.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lng", type=float, required=True)
    opts = parser.parse_args()
    run(opts.url, opts.lat, opts.lng)
