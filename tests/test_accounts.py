"""Browser sign-in and role boundaries with the normal evaluator still enabled."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from test_delivery import near, pytestmark  # noqa: F401

from app import app
from tomato import accounts


def test_signin_roles_and_evaluator(monkeypatch):
    password = "test-login-credential"
    salt = bytes(16)
    users = {
        f"{role}@example.test": {
            "id": str(uuid4()),
            "role": role,
            "salt": salt.hex(),
            "hash": accounts.digest(password, salt).hex(),
        }
        for role in ("rider", "customer", "restaurant", "admin")
    }
    monkeypatch.setenv("WEB_ACCOUNTS", json.dumps({"fleet": str(uuid4()), "users": users}))
    with TestClient(app, client=("browser-role-test", 50100)) as client:

        def enter(role):
            response = client.post(
                "/api/account/login", json={"email": role + "@example.test", "password": password}
            )
            assert response.json()["role"] == role
            assert (
                "HttpOnly" in response.headers["set-cookie"]
                and "SameSite=strict" in response.headers["set-cookie"]
            )
            return response.json()

        assert client.get("/api/account/session").status_code == 401
        assert client.get("/api/eval/comparison").status_code == 401
        response = client.post(
            "/api/eval/actors", json={"near": near, "customers": 1, "restaurants": 0, "riders": 0}
        )
        assert response.is_success
        assert (
            client.get(
                "/api/account/session",
                headers={"Authorization": "Bearer " + response.json()["customers"][0]["token"]},
            ).status_code
            == 401
        )
        result = client.post(
            "/api/account/login", json={"email": "admin@example.test", "password": "incorrect"}
        )
        assert result.status_code == 401 and result.json()["error"]["code"] == "INVALID_LOGIN"
        assert (
            client.post(
                "/api/account/login",
                json={"email": "rider@example.test", "password": password, "role": "admin"},
            ).status_code
            == 401
        )
        shop = enter("restaurant")
        buyer = enter("customer")
        auth = {"Authorization": "Bearer " + buyer["token"]}
        checkout = auth | {"Idempotency-Key": str(uuid4())}
        body = {"restaurant_id": shop["id"], "delivery": near, "total": 50}
        missing = client.post("/api/orders", json=body, headers=checkout)
        assert missing.status_code == 409 and missing.json()["error"]["code"] == "PICKUP_NOT_SET"
        assert missing.json()["error"]["request_id"] == missing.headers["X-Request-ID"]
        assert client.post(
            "/api/account/pickup", json=near, headers={"Authorization": "Bearer " + shop["token"]}
        ).is_success
        missing = client.post(
            "/api/orders", json={"restaurant_id": shop["id"], "total": 50}, headers=checkout
        )
        assert missing.status_code == 422 and missing.json()["error"]["code"] == "DELIVERY_REQUIRED"
        assert client.post("/api/account/pickup", json=near, headers=auth).status_code == 403
        assert client.get("/api/eval/comparison", headers=auth).status_code == 403
        assert (
            client.get("/api/account/restaurants", headers=auth).json()["restaurants"][0]["id"]
            == shop["id"]
        )
        new = client.post("/api/orders", json=body, headers=checkout)
        assert new.status_code == 201
        assert client.post("/api/orders", json=body, headers=checkout).json() == new.json()
        assert (
            client.post(
                "/api/orders/" + new.json()["id"] + "/status", json={"status": "ACCEPTED"}, headers=auth
            ).status_code
            == 403
        )
        rider = enter("rider")
        rider_auth = {"Authorization": "Bearer " + rider["token"]}
        assert client.get("/api/orders/" + new.json()["id"], headers=rider_auth).status_code == 404
        assert client.post(
            "/api/riders/" + rider["id"] + "/location", headers=rider_auth, json=near
        ).is_success
        admin = enter("admin")
        admin_auth = {"Authorization": "Bearer " + admin["token"]}
        assert client.get("/api/eval/comparison", headers=admin_auth).is_success
        assert client.get("/api/ops/delays", headers=admin_auth).is_success
        assert client.post("/api/account/logout").is_success
        assert client.get("/api/ops/delays", headers=admin_auth).status_code == 401
        assert client.post("/api/account/logout").is_success
        assert client.get("/api/account/session").status_code == 401


def test_refresh_replay_revokes_family_and_public_demo_has_no_ops_access(monkeypatch):
    from tomato.core import db

    settings = {
        "fleet": str(uuid4()),
        "users": {
            "private@example.test": {"id": str(uuid4()), "role": "customer", "salt": "00", "hash": "00"},
        },
    }
    monkeypatch.setenv("WEB_ACCOUNTS", json.dumps(settings))
    with TestClient(app, client=("browser-rotation-test", 50101)) as client:
        result = client.post(
            "/api/account/login",
            json={"email": accounts.PUBLIC_EMAIL, "password": accounts.PUBLIC_CODE, "role": "admin"},
        ).json()
        assert result["role"] == "demo"
        first = client.cookies.get(accounts.COOKIE)
        rotated = client.post("/api/account/refresh").json()
        second = client.cookies.get(accounts.COOKIE)
        assert first != second and rotated["expires_in"] == 600
        auth = {"Authorization": "Bearer " + rotated["token"]}
        assert client.get("/api/eval/comparison", headers=auth).is_success
        assert client.get("/api/ops/delays", headers=auth).status_code == 403
        client.cookies.set(accounts.COOKIE, first, domain="testserver.local", path="/api/account")
        assert client.post("/api/account/refresh").status_code == 401
        assert client.get("/api/account/session", headers=auth).status_code == 401
        client.cookies.set(accounts.COOKIE, second, domain="testserver.local", path="/api/account")
        assert client.post("/api/account/refresh").status_code == 401
        with db() as c:
            stored = c.execute(
                "SELECT digest,spent FROM browser_refresh_tokens WHERE digest=%s",
                (accounts.refresh_digest(first),),
            ).fetchone()
            assert stored["spent"] and bytes(stored["digest"]) != first.encode()
