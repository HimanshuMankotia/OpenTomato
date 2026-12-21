"""One complete remote, signed delivery flow, including a real 30-second reassignment."""

import argparse
import hmac
import json
import os
import time
from uuid import uuid4

import httpx
from dotenv import load_dotenv

load_dotenv()


def main(url, lat, lng):
    client = httpx.Client(base_url=url.rstrip("/") + "/api/", timeout=25)

    def call(path, actor=None, body=None, expected=200, **kwargs):
        headers = kwargs.pop("headers", {})
        if actor:
            headers["Authorization"] = "Bearer " + actor["token"]
        r = client.request(
            "POST" if body is not None or "content" in kwargs else "GET",
            path,
            headers=headers,
            json=body,
            **kwargs,
        )
        assert r.status_code == expected, (path, r.status_code, r.text[:200])
        return r.json()

    near = {"lat": lat, "lng": lng}
    group = call(
        "eval/actors", body=dict(riders=2, restaurants=1, customers=2, near=near, rider_capacity=2)
    )
    u, other = group["customers"]
    shop = group["restaurants"][0]
    a, b = group["riders"]

    def rider(r):
        return f"riders/{r['id']}"

    def ping(r, offset):
        call(rider(r) + "/location", r, dict(lat=lat + offset, lng=lng))

    order = dict(restaurant_id=shop["id"], total=213.5, delivery=dict(lat=lat + 0.008, lng=lng))
    key = {"Idempotency-Key": str(uuid4())}
    o = call("orders", u, order, 201, headers=key)
    assert call("orders", u, order, headers=key)["id"] == o["id"]
    path = "orders/" + o["id"]
    call(path, other, expected=404)

    def change(actor, status, expected=200):
        return call(path + "/status", actor, {"status": status}, expected)

    change(shop, "ACCEPTED", 409)
    raw = json.dumps(
        dict(id=str(uuid4()), type="payment.succeeded", data=dict(order_id=o["id"], amount=o["total"]))
    ).encode()
    t = str(int(time.time()))
    sig = hmac.new(os.environ["WEBHOOK_SECRET"].encode(), t.encode() + b"." + raw, "sha256").hexdigest()
    headers = {"X-Signature": f"t={t},v1={sig}"}
    call("payments/webhook", content=raw + b" ", headers=headers, expected=401)
    call("payments/webhook", content=raw, headers=headers)
    call("payments/webhook", content=raw, headers=headers, expected=409)
    print("Passed ownership, idempotency, payment gate, modified body and replay checks", flush=True)
    change(shop, "ACCEPTED")
    ping(a, 0)
    ping(b, 0.002)
    start = time.monotonic()
    change(shop, "READY")

    def wait_for(r, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            offers = call(rider(r) + "/offers", r)["offers"]
            if offers:
                assert offers[0]["order_id"] == o["id"]
                print("Offer observed after", round(time.monotonic() - start, 2), "seconds", flush=True)
                return rider(r) + "/offers/" + offers[0]["offer_id"] + "/accept"
            time.sleep(0.5)
        raise RuntimeError("Timed out waiting for offer")

    first = wait_for(a, 15)
    time.sleep(26)
    ping(a, 0)
    ping(b, 0.002)
    second = wait_for(b, 20)
    call(first, a, {}, 409)
    assert call(second, b, {})["rider_id"] == b["id"]
    change(b, "PICKED_UP")

    def stream():
        with client.stream(
            "GET", path + "/track", headers={"Authorization": "Bearer " + u["token"]}
        ) as r:
            r.raise_for_status()
            results = []
            for line in r.iter_lines():
                if not line.startswith("data: "):
                    continue
                view = json.loads(line[6:])
                results.append(view["eta_seconds"])
                if len(results) == 1:
                    ping(b, 0.006)
                elif len(results) > 1:
                    assert results[-1] < results[0], results
                    print("Live SSE ETA in seconds", results, flush=True)
                    return
            raise RuntimeError("Missing SSE update")

    stream()
    for question in ["Where is my order?", "Why is it late?"]:
        data = call("support/ask", u, dict(order_id=o["id"], question=question))
        assert data["status"] == "PICKED_UP"
        print(data["router"], data["selected_tool"], data["answer"], flush=True)
    assert change(b, "DELIVERED")["status"] == "DELIVERED"
    print("Passed expiry, late acceptance, reassignment, SSE, support and delivery")
    client.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", required=True)
    p.add_argument("--lat", required=True, type=float)
    p.add_argument("--lng", required=True, type=float)
    args = p.parse_args()
    main(args.url, args.lat, args.lng)
