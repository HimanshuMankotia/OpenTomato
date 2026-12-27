"""Authenticated catalog, checkout and live fleet isolation."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from test_delivery import pytestmark  # noqa: F401

from app import app
from scripts.kitchens import SAMPLES, seed
from tomato import accounts
from tomato.core import db


def test_marketplace_checkout_and_roles(monkeypatch):
    password = uuid4().hex
    salt = bytes(16)
    digest = accounts.digest(password, salt).hex()
    users = {
        role + "@example.test": dict(id=str(uuid4()), role=role, salt=salt.hex(), hash=digest)
        for role in ("customer", "rider", "admin")
    }
    monkeypatch.setenv("WEB_ACCOUNTS", json.dumps({"users": users, "fleet": str(uuid4())}))
    monkeypatch.setenv(
        "KITCHENS_1",
        json.dumps(
            [[i, str(uuid4()), f"shop{i}@example.test", salt.hex(), digest] for i in range(len(SAMPLES))]
        ),
    )
    monkeypatch.delenv("KITCHENS_2", raising=False)
    with db() as c:
        seed(c)
    with TestClient(app, client=("market-regression", 51015)) as client:

        def login(name):
            res = client.post(
                "/api/account/login", json={"email": name + "@example.test", "password": password}
            )
            assert res.is_success
            return {"Authorization": "Bearer " + res.json()["token"]}

        customer, shop, other, rider, admin = map(
            login, ("customer", "shop0", "shop1", "rider", "admin")
        )

        def catalog(headers):
            return client.get("/api/market/kitchens", headers=headers).json()["kitchens"]

        kitchens = catalog(customer)
        assert len(kitchens) == 20
        assert len({k["city"] for k in kitchens}) == 4
        assert all(
            sum(k["city"] == city for k in kitchens) == 5 for city in {k["city"] for k in kitchens}
        )
        assert len(catalog(shop)) == len(catalog(other)) == 1
        for headers in (customer, shop, other, rider):
            assert client.get("/api/market/monitor?all_fleets=true", headers=headers).status_code == 403
        first = catalog(shop)[0]
        point = {k: first[k] for k in ("lat", "lng")}
        dish = first["menu"][0]
        data = dict(restaurant_id=first["id"], delivery=point, items=[dict(dish, quantity=2)])

        def create(payload, key=None):
            return client.post(
                "/api/orders", headers=customer | {"Idempotency-Key": key or str(uuid4())}, json=payload
            )

        assert create(data | {"items": [dict(dish, price=1)]}).status_code == 409
        assert create(data | {"items": [], "total": 1}).status_code == 422
        assert create(data | {"delivery": {"lat": 0, "lng": 0}}).status_code == 422
        key = str(uuid4())
        result = create(data, key)
        assert result.status_code == 201
        order = result.json()
        assert order["total"] == dish["price"] * 2

        def inbox(headers):
            return client.get("/api/market/inbox", headers=headers).json()["orders"]

        assert not inbox(shop)
        assert client.post("/api/payments/eval/" + order["id"], headers=customer).is_success
        assert inbox(shop)[0]["items"][0]["quantity"] == 2
        assert not inbox(other) and not inbox(rider)
        assert client.get("/api/market/monitor", headers=admin).json()["orders"][0]["id"] == order["id"]
        edit = dict(menu=[dict(dish, price=500)], revision=first["revision"], is_open=True)
        assert client.post("/api/market/menu", headers=customer, json=edit).status_code == 403
        assert client.post("/api/market/menu", headers=shop, json=edit).is_success
        assert client.post("/api/market/menu", headers=shop, json=edit).status_code == 409
        with db() as c:
            seed(c)
        assert catalog(shop)[0]["menu"][0]["price"] == 500
        assert create(data, key).json()["id"] == order["id"]
        assert create(data).status_code == 409
        assert client.post(
            "/api/market/menu", headers=shop, json=edit | {"revision": 2, "is_open": False}
        ).is_success
        assert create(data | {"items": [dict(dish, price=500)]}).json()["error"]["code"] == "CLOSED"
