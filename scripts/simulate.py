"""Black-box, paced contention test. Synthetic motion is confined to this opt-in script."""

import argparse
import asyncio
import hmac
import json
import math
import os
import random
import statistics
import time
from collections import Counter
from uuid import uuid4

import aiohttp
from dotenv import load_dotenv

load_dotenv()


def operation(path):
    """Record fixed operation names only, never URLs, IDs or request bodies."""
    segments = path.split("/")
    if segments[0] == "orders":
        return {1: "create_order", 2: "read_order", 3: "set_status"}.get(len(segments), "other")
    if segments[0] == "riders" and segments[-1] in ("location", "offers", "accept"):
        return segments[-1]
    if path == "payments/webhook":
        return "payment"
    return "other"


async def run(args):
    n, m = args.orders, args.riders
    lat, lng = args.lat, args.lng
    secret = os.environ["WEBHOOK_SECRET"].encode()
    async with aiohttp.ClientSession(
        base_url=args.url.rstrip("/") + "/api/",
        connector=aiohttp.TCPConnector(limit=36, keepalive_timeout=8),
        timeout=aiohttp.ClientTimeout(total=30, sock_read=8),
    ) as client:
        retries = Counter()
        retry_operations = Counter()

        def record_retry(path, reason):
            retries[reason] += 1
            retry_operations[f"{operation(path)}.{reason}"] += 1

        async def call(path, actor=None, data=None, headers=None, raw=None):
            h = headers or {}
            if actor:
                h["Authorization"] = "Bearer " + actor["token"]
            method = "GET" if data is None and raw is None else "POST"
            # A dropped response does not establish whether the transaction committed.
            # Preserve checkout keys and webhook bytes. Reconcile ambiguous 409s by reading back.
            for attempt in range(4):
                try:
                    async with client.request(method, path, headers=h, json=data, data=raw) as res:
                        if res.status == 409 and attempt and path.endswith("/status"):
                            view = await call(path.removesuffix("/status"), actor)
                            if view["status"] == data["status"]:
                                return view
                        if res.status == 409 and attempt and raw:
                            oid = json.loads(raw)["data"]["order_id"]
                            view = await call("orders/" + oid, shop_for[oid])
                            if view["payment_status"] == "SUCCEEDED":
                                return view
                        if res.status in (429, 503) and "Retry-After" in res.headers:
                            # A time-sensitive offer can expire while we sleep.
                            if attempt < 3 and not path.endswith("/accept") and path != "eval/actors":
                                wait = int(res.headers["Retry-After"])
                                record_retry(path, str(res.status))
                                res.release()
                                await asyncio.sleep(wait + random.uniform(0, 0.25 * 2**attempt))
                                continue
                        elif res.status in (502, 503, 504):
                            raise aiohttp.ServerDisconnectedError(f"upstream {res.status}")
                        if res.status >= 400:
                            raise RuntimeError(
                                f"{method} {path} {res.status} {(await res.text())[:180]}"
                            )
                        return await res.json()
                except (
                    aiohttp.ClientConnectionError,
                    aiohttp.ClientPayloadError,
                    TimeoutError,
                    OSError,
                ) as exc:
                    if attempt == 3 or path == "eval/actors":
                        raise
                    record_retry(path, type(exc).__name__)
                    await asyncio.sleep(random.uniform(0, 0.25 * 2**attempt))

        people = await call(
            "eval/actors",
            data=dict(
                riders=m,
                customers=m,
                restaurants=args.restaurants,
                rider_capacity=2,
                near=dict(lat=lat, lng=lng),
            ),
        )
        shops = people["restaurants"]
        shop_for = {}
        riders = people["riders"]
        gps = []
        ready_at = {}
        accepted = {}
        occupied = Counter()
        latencies = []
        stop = asyncio.Event()

        async def fix(i, t):
            theta = i * 2 * math.pi / m + t / 90
            offset = (1 + i % 10) * 0.00065
            start = time.monotonic()
            await call(
                f"riders/{riders[i]['id']}/location",
                riders[i],
                dict(lat=lat + offset * math.sin(theta), lng=lng + offset * math.cos(theta)),
            )
            gps.append(time.monotonic() - start)

        async def start_order(i):
            await asyncio.sleep(max(0, start + i * args.seconds / n - time.monotonic()))
            customer = people["customers"][i % m]
            shop = shops[i % len(shops)]
            o = await call(
                "orders",
                customer,
                dict(
                    restaurant_id=shop["id"],
                    total=100 + i,
                    delivery=dict(lat=lat + 0.005 + 0.0001 * (i % 10), lng=lng + 0.005),
                ),
                {"Idempotency-Key": str(uuid4())},
            )
            oid = o["id"]
            shop_for[oid] = shop
            raw = json.dumps(
                dict(
                    id=str(uuid4()), type="payment.succeeded", data=dict(order_id=oid, amount=o["total"])
                )
            ).encode()
            ts = str(int(time.time()))
            sig = hmac.new(secret, ts.encode() + b"." + raw, "sha256").hexdigest()
            await call("payments/webhook", headers={"X-Signature": f"t={ts},v1={sig}"}, raw=raw)
            for state in ("ACCEPTED", "READY"):
                if state == "READY":
                    ready_at[oid] = time.monotonic()
                await call(f"orders/{oid}/status", shop, dict(status=state))

        async def rider(i, r):
            uid = r["id"]
            await asyncio.sleep(i / m)
            next_ping = start + 2.5 + 5 * i / m
            while not stop.is_set():
                now = time.monotonic()
                if now >= next_ping:
                    await fix(i, now - start)
                    next_ping += 5
                if occupied[uid] < r["capacity"]:
                    offers = (await call(f"riders/{uid}/offers", r))["offers"]
                    for f in offers:
                        result = await call(f"riders/{uid}/offers/{f['offer_id']}/accept", r, {})
                        oid = result["id"]
                        assert result["rider_id"] == uid and oid == f["order_id"]
                        assert oid not in accepted, "Duplicate assignment"
                        accepted[oid] = uid
                        occupied[uid] += 1
                        assert occupied[uid] <= r["capacity"], "Capacity violation"
                        latencies.append(time.monotonic() - ready_at[oid])
                await asyncio.sleep(1)

        await asyncio.gather(*(fix(i, 0) for i in range(m)))
        start = time.monotonic()
        fleet = [asyncio.create_task(rider(i, r)) for i, r in enumerate(riders)]
        await asyncio.gather(*(start_order(i) for i in range(n)))
        submitted = time.monotonic() - start
        for _ in range(60):
            if len(accepted) >= min(n, 2 * m):
                break
            await asyncio.sleep(0.25)
        stop.set()
        await asyncio.gather(*fleet)

        restaurants_by_rider = {uid: set() for uid in occupied}
        for oid, uid in accepted.items():
            restaurants_by_rider[uid].add(shop_for[oid]["id"])
        independent = {uid for uid, shops_seen in restaurants_by_rider.items() if len(shops_seen) > 1}

        async def check(oid):
            view = await call(f"orders/{oid}", shop_for[oid])
            assert view["rider_id"] == accepted.get(oid)
            assert sum(e["event"] == "RIDER_ASSIGNED" for e in view["timeline"]) == int(oid in accepted)
            if view["rider_id"] in independent:
                assert not view["batch"] and view["stop_number"] is None, "False shared route"
            return view["dispatch_status"]

        states = Counter(await asyncio.gather(*(check(o) for o in ready_at)))

        def p95(samples):
            return (
                round(statistics.quantiles(samples, n=100, method="inclusive")[94] * 1000)
                if len(samples) > 1
                else None
            )

        print(
            json.dumps(
                dict(
                    orders=len(ready_at),
                    riders=m,
                    restaurants=len(shops),
                    multi_restaurant_riders=len(independent),
                    submission_seconds=round(submitted, 2),
                    states=states,
                    max_load=max(occupied.values(), default=0),
                    gps_writes=len(gps),
                    gps_p95_ms=p95(gps),
                    ready_to_accept_p95_ms=p95(latencies),
                    unique_assignments=len(accepted),
                    transport_retries=retries,
                    retries_by_operation=retry_operations,
                ),
                indent=2,
            )
        )
        assert len(ready_at) == n and len(accepted) == min(n, m * 2), "Capacity was not filled"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--riders", type=int, default=100)
    parser.add_argument(
        "--restaurants", type=int, default=1, help="Rotate orders across 1 to 100 test kitchens"
    )
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lng", type=float, required=True)
    args = parser.parse_args()
    if not 1 <= args.restaurants <= 100:
        parser.error("--restaurants must be between 1 and 100")
    asyncio.run(run(args))
