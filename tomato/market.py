"""Browser marketplace. Existing order and assignment records are the source of truth."""

from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from .core import auth, db, one, require
from .geo import dest, distance, pickup, require_pickup
from .limits import limit
from .models import Body

router = APIRouter(prefix="/api/market", tags=["Marketplace"])


class Dish(Body):
    name: str = Field(min_length=1, max_length=100)
    price: int = Field(strict=True, ge=1, le=100000)


class Menu(Body):
    menu: list[Dish] = Field(min_length=1, max_length=60)
    is_open: bool
    revision: int

    @model_validator(mode="after")
    def unique_names(self):
        if len({d.name.casefold() for d in self.menu}) != len(self.menu):
            raise ValueError("Use distinct dish names.")
        return self


def check_cart(c, u, body, key):
    # Serialize against price and pin edits until the order snapshot is committed.
    shop = one(
        c,
        """SELECT k.menu,k.is_open,a.lat,a.lng FROM kitchens k JOIN actors a ON a.id=k.id
                    WHERE k.id=%s AND a.fleet=%s FOR SHARE OF k,a""",
        body.restaurant_id,
        u.fleet,
    )
    if not shop:
        return
    if one(c, "SELECT id FROM orders WHERE customer_id=%s AND idempotency_key=%s", u.id, key):
        return  # insert_order will compare the original request fingerprint.
    require(shop["is_open"], 409, "CLOSED", "Kitchen is closed. Refresh the menu.")
    require_pickup(shop["lat"], shop["lng"])
    require(body.delivery and body.items, 422, "EMPTY_CART", "Choose dishes and a drop-off.")
    prices = {dish["name"]: dish["price"] for dish in shop["menu"]}
    for item in body.items:
        require(
            prices.get(item.name) == item.price,
            409,
            "MENU_CHANGED",
            "Menu changed. Refresh and review your cart.",
        )
    body.total = Decimal(sum(prices[item.name] * item.quantity for item in body.items))
    require(
        distance(shop, body.delivery.model_dump()) <= 15000,
        422,
        "OUTSIDE_AREA",
        "Choose a drop-off within 15 km of this kitchen.",
    )


@router.get("/kitchens")
def catalog(u=Depends(auth)):
    u.check("customer", "restaurant")
    limit("details", u.id)
    with db() as c:
        result = {
            "kitchens": c.execute(
                """SELECT k.*,a.lat,a.lng FROM kitchens k JOIN actors a ON k.id=a.id
            WHERE a.fleet=%s AND (%s OR a.id=%s) ORDER BY k.city,k.name""",
                (u.fleet, u.role == "customer", u.id),
            ).fetchall()
        }
        if u.browser and u.role == "customer":
            practice = one(c, "SELECT restaurant_id FROM sandbox_accounts WHERE customer_id=%s", u.id)
            if practice:
                result["practice_kitchen_id"] = practice["restaurant_id"]
        return result


@router.post("/menu")
def edit(body: Menu, u=Depends(auth)):
    u.check("restaurant")
    limit("status", u.id)
    with db() as c:
        row = one(
            c,
            """UPDATE kitchens SET menu=%s,is_open=%s,revision=revision+1
            WHERE id=%s AND revision=%s RETURNING revision""",
            Jsonb(body.model_dump()["menu"]),
            body.is_open,
            u.id,
            body.revision,
        )
        require(row, 409, "STALE_MENU", "Refresh before editing this menu again.")
        return row


def payout(row):
    # Test quote in INR. Use the recorded offer distance, never the moving rider fix.
    trip_m = row["distance_m"] + distance(pickup(row), dest(row))
    return {
        "km": round(trip_m / 1000, 2),
        "rupees": round(25 + 8 * trip_m / 1000) + (15 if row["surge"] else 0),
    }


@router.get("/inbox")
def inbox(u=Depends(auth)):
    u.check("rider", "restaurant", "customer")
    limit("details", u.id)
    with db() as c:
        offers = []
        if u.role == "rider":
            offers = c.execute(
                """SELECT f.id AS offer_id,f.order_id,f.distance_m,f.surge,
                extract(epoch from f.expires_at-clock_timestamp()) AS seconds_left,
                k.name,k.area,o.pickup_lat,o.pickup_lng,o.lat,o.lng
                FROM offers f JOIN orders o ON o.id=f.order_id
                LEFT JOIN kitchens k ON k.id=o.restaurant_id JOIN locations l ON l.rider_id=f.rider_id
                WHERE f.rider_id=%s AND f.state='PENDING' AND f.expires_at>clock_timestamp()
                AND l.seen>clock_timestamp()-interval '60 seconds' ORDER BY f.expires_at""",
                (u.id,),
            ).fetchall()
            for offer in offers:
                offer["quote"] = payout(offer)
                del offer["lat"], offer["lng"]
        rows = c.execute(
            """SELECT o.id,o.status,o.paid,o.total,o.items,o.created_at,k.name,k.area,
                o.pickup_lat,o.pickup_lng,o.lat,o.lng,f.distance_m,f.surge
            FROM orders o LEFT JOIN kitchens k ON k.id=o.restaurant_id
            LEFT JOIN assignments m ON m.order_id=o.id LEFT JOIN offers f ON f.id=m.offer_id
            WHERE o.fleet=%s AND (o.customer_id=%s OR (o.restaurant_id=%s AND o.paid) OR o.rider_id=%s)
            ORDER BY (o.status IN ('DELIVERED','CANCELLED')),o.created_at DESC LIMIT 100""",
            (u.fleet, u.id, u.id, u.id),
        ).fetchall()
        for row in rows:
            if u.role == "rider" and row["distance_m"] is not None:
                row["quote"] = payout(row)
            if u.role != "rider" or row["status"] in ("DELIVERED", "CANCELLED"):
                del row["lat"], row["lng"]
        return {"offers": offers, "orders": rows}


@router.get("/monitor")
def monitor(page: int = Query(0, ge=0, le=100000), all_fleets: bool = False, u=Depends(auth)):
    u.check("admin")
    limit("analytics", u.id)
    with db() as c:
        counts = c.execute(
            """SELECT status,count(*) AS n FROM orders
            WHERE fleet=%s OR %s GROUP BY status""",
            (u.fleet, all_fleets),
        ).fetchall()
        rows = c.execute(
            """WITH recent AS (
            SELECT * FROM orders WHERE fleet=%s OR %s ORDER BY created_at DESC,id DESC LIMIT 40 OFFSET %s)
            SELECT o.id,o.status,o.paid,o.total,o.created_at,o.rider_id,o.restaurant_id,o.items,
                o.pickup_lat,o.pickup_lng,o.lat,o.lng,k.name,k.city,l.lat AS rider_lat,l.lng AS rider_lng,
                l.seen, l.seen>clock_timestamp()-interval '60 seconds' AS online,
                f.rider_id AS offered_to,f.expires_at,f.distance_m,f.surge,
                (SELECT jsonb_agg(jsonb_build_object('event',event,'at',at) ORDER BY id)
                 FROM events WHERE order_id=o.id) AS timeline
            FROM recent o LEFT JOIN kitchens k ON k.id=o.restaurant_id
            LEFT JOIN offers f ON f.order_id=o.id AND (f.state='ACCEPTED' OR
                (f.state='PENDING' AND f.expires_at>clock_timestamp()))
            LEFT JOIN locations l ON l.rider_id=coalesce(o.rider_id,f.rider_id)
                AND o.status IN ('READY','PICKED_UP')
            ORDER BY o.created_at DESC,o.id DESC""",
            (u.fleet, all_fleets, page * 40),
        ).fetchall()
        for row in rows:
            if row["distance_m"] is not None:
                row["quote"] = payout(row)
        return {"counts": {r["status"]: r["n"] for r in counts}, "orders": rows}
