"""Count SQL statements and time local worker and API operations on an isolated test DB."""

import hmac
import json
import os
import statistics
import time
from collections import defaultdict
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from psycopg import Connection

import app
from tomato import core, dispatch


def run():
    if (
        core.HOSTED
        or os.getenv("ALLOW_DB_TESTS") != "1"
        or urlsplit(os.environ["DATABASE_URL"]).hostname not in ("localhost", "127.0.0.1", "::1")
    ):
        raise SystemExit("Use an isolated, migrated local test database with ALLOW_DB_TESTS=1")
    timings = defaultdict(list)
    statements = defaultdict(list)
    calls = 0
    original = Connection.execute

    def counted(c, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original(c, *args, **kwargs)

    @contextmanager
    def measure(name):
        start = time.perf_counter()
        before = calls
        yield
        timings[name].append(1000 * (time.perf_counter() - start))
        statements[name].append(calls - before)

    with TestClient(app.app) as client, patch.object(Connection, "execute", counted):

        def call(name, path, user, data=None, key=None):
            headers = {"Authorization": "Bearer " + user["token"]}
            if key:
                headers["Idempotency-Key"] = key
            with measure(name):
                res = client.request(
                    "GET" if data is None else "POST", "/api/" + path, headers=headers, json=data
                )
                res.raise_for_status()
                return res.json()

        point = {"lat": 12.971, "lng": 77.594}
        group = client.post(
            "/api/eval/actors",
            json={"customers": 1, "restaurants": 1, "riders": 100, "near": point, "rider_capacity": 2},
        )
        group.raise_for_status()
        actors = group.json()
        customer, shop = actors["customers"][0], actors["restaurants"][0]
        fleet = sorted(actors["riders"], key=lambda a: a["id"])

        def endpoint(rider, path):
            return f"riders/{rider['id']}/{path}"

        for rider in fleet:
            call("gps", endpoint(rider, "location"), rider, point)
            assert not call("poll_empty", endpoint(rider, "offers"), rider)["offers"]
        # Equal distances make the documented ID tie break deterministic.
        for i in range(220):
            order = call(
                "create",
                "orders",
                customer,
                dict(restaurant_id=shop["id"], total=25, delivery=point | {"lat": 12.976}),
                str(uuid4()),
            )
            oid = order["id"]
            raw = json.dumps(
                dict(
                    id=str(uuid4()),
                    type="payment.succeeded",
                    data=dict(order_id=oid, amount=order["total"]),
                )
            ).encode()
            ts = str(int(time.time()))
            sig = hmac.new(
                os.environ["WEBHOOK_SECRET"].encode(), ts.encode() + b"." + raw, "sha256"
            ).hexdigest()
            with measure("payment"):
                client.post(
                    "/api/payments/webhook", headers={"X-Signature": f"t={ts},v1={sig}"}, content=raw
                ).raise_for_status()
            for state in ("ACCEPTED", "READY"):
                call(state, "orders/" + oid + "/status", shop, dict(status=state))
            with measure("dispatch" if i < 200 else "no_slots"):
                assert dispatch.process(UUID(oid))
            if i >= 200:
                continue
            rider = fleet[i // 2]
            offer = call("poll_offer", endpoint(rider, "offers"), rider)["offers"][0]
            assert offer["order_id"] == oid
            view = call(
                "accept_" + ("second" if i % 2 else "first"),
                endpoint(rider, "offers/" + offer["offer_id"] + "/accept"),
                rider,
                {},
            )
            assert view["rider_id"] == rider["id"]
    core._pool.close()
    print("operation samples SQL_calls_per_request median_ms p95_ms")
    for name, values in timings.items():
        print(
            name,
            len(values),
            round(statistics.mean(statements[name]), 2),
            round(statistics.median(values), 3),
            round(statistics.quantiles(values, n=100, method="inclusive")[94], 3),
        )


if __name__ == "__main__":
    run()
