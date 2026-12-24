"""Measure READY phases against a migrated loopback PostgreSQL test database."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from statistics import median, quantiles
from time import perf_counter, sleep
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import app
from tomato import core, dispatch, orders


def measure(url, user, order_id, hold_ms):
    row = {}
    stages = iter(("lock_round_trip", "write_and_publish"))
    original_pipeline = psycopg.Connection.pipeline

    @contextmanager
    def pipeline(conn):
        phase = next(stages)
        start = perf_counter()
        with original_pipeline(conn) as active:
            yield active
        row[phase] = (perf_counter() - start) * 1000

    def publish(*args):
        start = perf_counter()
        dispatch_noop(*args)
        row["local_publish"] = (perf_counter() - start) * 1000

    dispatch_noop = dispatch.publish
    with core.db() as conn, ThreadPoolExecutor(max_workers=1) as executor:
        if hold_ms:
            with psycopg.connect(url, autocommit=True) as blocker:
                blocker.execute("BEGIN")
                blocker.execute("SELECT id FROM orders WHERE id=%s FOR UPDATE", (order_id,))
                with (
                    patch.object(psycopg.Connection, "pipeline", pipeline),
                    patch.object(dispatch, "publish", publish),
                ):
                    ready = executor.submit(orders.transition, conn, user, order_id, "READY")
                    deadline = perf_counter() + 2
                    while not blocker.execute(
                        "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (conn.info.backend_pid,)
                    ).fetchone()[0]:
                        if perf_counter() >= deadline:
                            blocker.execute("ROLLBACK")
                            raise RuntimeError("READY did not wait for the test row lock")
                        sleep(0.001)
                    sleep(hold_ms / 1000)
                    blocker.execute("COMMIT")
                    result = ready.result(timeout=5)
        else:
            with (
                patch.object(psycopg.Connection, "pipeline", pipeline),
                patch.object(dispatch, "publish", publish),
            ):
                result = orders.transition(conn, user, order_id, "READY")
        assert result["status"] == "READY"
        # Measure the commit explicitly on this connection. Pool exit sees
        # an idle transaction and has no pending write to commit.
        started = perf_counter()
        conn.commit()
        row["commit"] = (perf_counter() - started) * 1000
    return row


def prepare(client, customer, shop):
    head = {"Authorization": "Bearer " + customer["token"]}
    created = client.post(
        "/api/orders",
        headers=head | {"Idempotency-Key": uuid4().hex},
        json={"restaurant_id": shop["id"], "total": 25},
    )
    created.raise_for_status()
    oid = created.json()["id"]
    client.post(f"/api/payments/eval/{oid}", headers=head).raise_for_status()
    client.post(
        f"/api/orders/{oid}/status",
        headers={"Authorization": "Bearer " + shop["token"]},
        json={"status": "ACCEPTED"},
    ).raise_for_status()
    return UUID(oid)


def summarize(values):
    return {
        "median_ms": round(median(values), 3),
        "p95_ms": round(quantiles(values, n=100, method="inclusive")[94], 3),
    }


def run():
    url = os.environ["DATABASE_URL"]
    if core.HOSTED or conninfo_to_dict(url).get("host") not in {"127.0.0.1", "::1", "localhost"}:
        raise SystemExit("Use a migrated loopback test database")
    if os.getenv("ALLOW_DB_TESTS") != "1":
        raise SystemExit("Enable ALLOW_DB_TESTS on the dedicated test database")
    try:
        with TestClient(app) as client:
            cohort = client.post(
                "/api/eval/actors",
                json={"customers": 1, "restaurants": 1, "riders": 0, "near": {"lat": 12.971, "lng": 77.594}},
            )
            cohort.raise_for_status()
            customer, shop = cohort.json()["customers"][0], cohort.json()["restaurants"][0]
            shop_id = UUID(shop["id"])
            with core.db() as conn:
                fleet = core.one(conn, "SELECT fleet FROM actors WHERE id=%s", shop_id)["fleet"]
            user = core.User(shop_id, "restaurant", fleet, 0)
            results = {}
            for hold in (0, 50):
                rows = [measure(url, user, prepare(client, customer, shop), hold) for _ in range(30)]
                results[f"lock_hold_{hold}_ms"] = {k: summarize([r[k] for r in rows]) for k in rows[0]}
            execution = []
            for _ in range(30):
                order_id = prepare(client, customer, shop)
                with core.db() as conn:
                    lock = core.one(
                        conn,
                        """
                        SELECT clock_timestamp() AS due FROM orders WHERE id=%s FOR UPDATE
                    """,
                        order_id,
                    )
                    plan = conn.execute(
                        "EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON) " + orders.KITCHEN_SQL,
                        ("READY", order_id, lock["due"]),
                    ).fetchone()["QUERY PLAN"][0]
                    execution.append(plan["Execution Time"])
                    conn.rollback()
            results["postgres_ready_write_execution"] = summarize(execution)
            print(json.dumps(results, indent=2))
    finally:
        if core._pool is not None:
            core._pool.close()


if __name__ == "__main__":
    run()
