"""Browser sign-in and role boundaries with the normal evaluator still enabled."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from test_delivery import near, pytestmark  # noqa: F401

from app import app
from tomato import accounts


def test_signup_creates_isolated_customer_restaurant_and_rider_workspaces(monkeypatch):
    from tomato import dispatch
    from tomato.core import db

    monkeypatch.setenv(
        "WEB_ACCOUNTS",
        json.dumps(
            {
                "fleet": str(uuid4()),
                "users": {"member@example.test": {"role": "customer"}},
            }
        ),
    )
    monkeypatch.delenv("KITCHENS_1", raising=False)
    monkeypatch.delenv("KITCHENS_2", raising=False)
    email = f"practice-{uuid4()}@example.test"
    password = uuid4().hex
    body = {"email": email, "password": password}

    def auth(reply):
        assert reply.is_success, reply.status_code
        return {"Authorization": "Bearer " + reply.json()["token"]}

    with (
        TestClient(app, client=("signup-buyer", 50110)) as buyer,
        TestClient(app, client=("signup-kitchen", 50111)) as kitchen,
        TestClient(app, client=("signup-rider", 50112)) as rider,
        TestClient(app, client=("signup-other", 50113)) as other,
    ):
        signup = "/api/account/signup"
        login = "/api/account/login"
        assert buyer.post(signup, json=body | {"role": "admin"}).status_code == 422
        assert buyer.post(signup, json=body | {"password": "short"}).status_code == 422
        assert buyer.post(signup, json=body | {"email": accounts.PUBLIC_EMAIL}).status_code == 409
        assert buyer.post(signup, json=body | {"email": "member@example.test"}).status_code == 409
        created = buyer.post(signup, json=body)
        assert created.status_code == 201 and created.json()["role"] == "customer"
        assert buyer.post(signup, json=body | {"email": email.upper()}).status_code == 409
        assert buyer.post(login, json=body | {"role": "admin"}).status_code == 401
        buyer_auth = auth(buyer.post("/api/account/refresh"))
        assert buyer.get("/api/ops/delays", headers=buyer_auth).status_code == 403
        assert buyer.get("/api/eval/comparison", headers=buyer_auth).status_code == 403
        catalog = buyer.get("/api/market/kitchens", headers=buyer_auth).json()
        assert len(catalog["kitchens"]) == 20
        shop = next(k for k in catalog["kitchens"] if k["id"] == catalog["practice_kitchen_id"])
        restaurant_auth = auth(kitchen.post(login, json=body | {"role": "restaurant"}))
        assert kitchen.get("/api/market/kitchens", headers=restaurant_auth).json()["kitchens"] == [shop]
        rider_login = rider.post(login, json=body | {"role": "rider"})
        assert rider_login.json()["role"] == "rider"
        rid = rider_login.json()["id"]
        rider_auth = auth(rider.post("/api/account/refresh"))
        point = {"lat": shop["lat"], "lng": shop["lng"]}
        assert rider.post(f"/api/riders/{rid}/location", json=point, headers=rider_auth).is_success
        checkout = {
            "restaurant_id": shop["id"],
            "items": [shop["menu"][0] | {"quantity": 1}],
            "delivery": point,
        }
        created_order = buyer.post(
            "/api/orders", json=checkout, headers=buyer_auth | {"Idempotency-Key": uuid4().hex}
        )
        assert created_order.status_code == 201
        order = created_order.json()["id"]
        assert buyer.post(f"/api/payments/eval/{order}", headers=buyer_auth).is_success
        assert kitchen.get("/api/market/inbox", headers=restaurant_auth).json()["orders"]
        for step in ("ACCEPTED", "READY"):
            assert kitchen.post(
                f"/api/orders/{order}/status", json={"status": step}, headers=restaurant_auth
            ).is_success
        assert dispatch.process(order)
        offers = rider.get(f"/api/riders/{rid}/offers", headers=rider_auth).json()["offers"]
        assert len(offers) == 1 and offers[0]["order_id"] == order
        offer = offers[0]["offer_id"]
        assert rider.post(f"/api/riders/{rid}/offers/{offer}/accept", headers=rider_auth).is_success
        for step in ("PICKED_UP", "DELIVERED"):
            assert rider.post(
                f"/api/orders/{order}/status", json={"status": step}, headers=rider_auth
            ).is_success
        other_auth = auth(other.post(signup, json=body | {"email": f"other-{uuid4()}@example.test"}))
        other_catalog = other.get("/api/market/kitchens", headers=other_auth).json()
        assert len(other_catalog["kitchens"]) == 20
        assert set(k["id"] for k in catalog["kitchens"]).isdisjoint(
            k["id"] for k in other_catalog["kitchens"]
        )
        assert other.get(f"/api/orders/{order}", headers=other_auth).status_code == 404
        assert (
            other.post(
                "/api/orders", json=checkout, headers=other_auth | {"Idempotency-Key": uuid4().hex}
            ).status_code
            == 404
        )
        assert rider.post("/api/account/logout").is_success
        assert rider.get("/api/account/session", headers=rider_auth).status_code == 401
        with db() as c:
            record = c.execute(
                "SELECT salt,password_hash FROM sandbox_accounts WHERE email=%s", (email,)
            ).fetchone()
            assert record["password_hash"] != password.encode()
            assert record["password_hash"] == accounts.digest(password, bytes(record["salt"]))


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
