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
            assert response.json() == {"role": role}
            assert (
                "HttpOnly" in response.headers["set-cookie"]
                and "SameSite=strict" in response.headers["set-cookie"]
            )
            return client.get("/api/account/session").json()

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
            == 422
        )
        shop = enter("restaurant")
        assert client.post("/api/account/pickup", json=near).is_success
        buyer = enter("customer")
        assert client.post("/api/account/pickup", json=near).status_code == 403
        assert client.get("/api/eval/comparison").status_code == 403
        assert client.get("/api/account/restaurants").json()["restaurants"][0]["id"] == shop["id"]
        auth = {"Authorization": "Bearer " + buyer["token"]}
        new = client.post(
            "/api/orders",
            json={"restaurant_id": shop["id"], "delivery": near, "total": 50},
            headers=auth | {"Idempotency-Key": str(uuid4())},
        )
        assert new.status_code == 201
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
        assert enter("admin")["token"] is None
        assert client.get("/api/eval/comparison").is_success
        assert client.post("/api/account/logout").is_success
        assert client.get("/api/account/session").status_code == 401
