"""Exercise two independent rider slots and a waiting order on a disposable evaluation fleet."""

import argparse
import time
from uuid import uuid4

import httpx


def verify(api, near):
    def call(path, actor=None, body=None, expected=200):
        headers = {"Authorization": "Bearer " + actor["token"]} if actor else {}
        if path == "orders":
            headers["Idempotency-Key"] = str(uuid4())
        response = api.request("GET" if body is None else "POST", path, headers=headers, json=body)
        assert response.status_code == expected, (path, response.status_code)
        return response.json()

    group = call(
        "eval/actors", body=dict(riders=1, customers=1, restaurants=2, near=near, rider_capacity=2)
    )
    rider = group["riders"][0]
    customer = group["customers"][0]
    shop, other = group["restaurants"]
    path = f"riders/{rider['id']}"

    def transition(oid, actor, status):
        return call(f"orders/{oid}/status", actor, {"status": status})

    def ready(restaurant):
        order = call(
            "orders", customer, dict(restaurant_id=restaurant["id"], delivery=near, total=30), 201
        )
        oid = order["id"]
        call(f"payments/eval/{oid}", customer, {})
        transition(oid, restaurant, "ACCEPTED")
        transition(oid, restaurant, "READY")
        return oid

    def accept(oid):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            offers = call(path + "/offers?details=true", rider)["offers"]
            if offers:
                (offer,) = offers
                assert offer["order_id"] == oid and offer["batch_with"] is None
                view = call(f"{path}/offers/{offer['offer_id']}/accept", rider, {})
                assert view["rider_id"] == rider["id"] and not view["batch"]
                return
            time.sleep(0.5)
        raise RuntimeError("Timed out waiting for a free slot")

    call(path + "/location", rider, near)
    first = ready(shop)
    accept(first)
    second = ready(other)
    accept(second)
    for oid in (first, second):
        view = call("orders/" + oid, customer)
        assert view["rider_location"]["online"] and view["eta_seconds"] > 0
        assert not view["batch"] and view["stop_number"] is None
        transition(oid, rider, "PICKED_UP")
    waiting = ready(other)
    call(path + "/location", rider, near)
    assert not call(path + "/offers", rider)["offers"]
    assert call("orders/" + waiting, customer)["dispatch_status"] == "SEARCHING"
    transition(first, rider, "DELIVERED")
    accept(waiting)
    transition(waiting, rider, "PICKED_UP")
    for oid in (second, waiting):
        final = transition(oid, rider, "DELIVERED")
        assert sum(e["event"] == "RIDER_ASSIGNED" for e in final["timeline"]) == 1
    print("Passed two independent restaurants, full capacity, slot release and assignment after pickup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lng", type=float, required=True)
    args = parser.parse_args()
    with httpx.Client(base_url=args.url.rstrip("/") + "/api/", timeout=25) as client:
        verify(client, {"lat": args.lat, "lng": args.lng})
