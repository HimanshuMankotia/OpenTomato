"""Provisioned browser accounts. Evaluator JWTs cannot start a browser session."""

import hashlib
import hmac
import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from .core import HOSTED, bearer, client_ip, db, identity, one, require, token
from .limits import limit
from .models import Body, Point

router = APIRouter(prefix="/api/account", tags=["Accounts"])
COOKIE = "tomato_refresh"
REFRESH_DAYS = 7
ACCESS_SECONDS = 600
PUBLIC_EMAIL = "judge@opentomato.demo"
PUBLIC_CODE = "OpenTomato-Guest-Demo"


class Login(Body):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=1, max_length=128)
    role: Literal["customer", "restaurant", "rider", "admin"] | None = None


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024)


def config():
    settings = json.loads(os.getenv("WEB_ACCOUNTS", "{}"))
    for part in ("KITCHENS_1", "KITCHENS_2"):
        for index, uid, email, salt, hashed in json.loads(os.getenv(part) or "[]"):
            settings["users"][email] = dict(
                id=uid, role="restaurant", sample=index, salt=salt, hash=hashed
            )
    return settings


def find_account(settings, email):
    if email == PUBLIC_EMAIL and settings.get("users"):
        return {
            "id": str(uuid5(UUID(settings["fleet"]), PUBLIC_EMAIL)),
            "role": "demo",
            "salt": "public-demo-v1",
        }
    return settings.get("users", {}).get(email)


def verify_family(family, user):
    settings = config()
    with db() as c:
        record = one(
            c,
            """SELECT email,version FROM browser_sessions
                        WHERE id=%s AND NOT revoked AND expires_at>clock_timestamp()""",
            family,
        )
    actor = record and find_account(settings, record["email"])
    require(
        actor
        and actor["salt"] == record["version"]
        and str(user.id) == actor["id"]
        and user.role == actor["role"]
        and str(user.fleet) == settings["fleet"],
        401,
        "UNAUTHORIZED",
        "Sign in to continue.",
    )
    return actor, settings


def session(credentials=Depends(bearer)):
    return identity(credentials, browser_only=True)


def refresh_digest(value):
    return hashlib.sha256(value.encode()).digest()


def next_refresh(c, family):
    value = secrets.token_urlsafe(32)
    c.execute(
        "INSERT INTO browser_refresh_tokens(digest,family) VALUES(%s,%s)",
        (refresh_digest(value), family),
    )
    return value


def issue(res, actor, settings, family, refresh, expires):
    ttl = max(1, int((expires - datetime.now(UTC)).total_seconds()))
    res.set_cookie(
        COOKIE,
        refresh,
        max_age=ttl,
        httponly=True,
        secure=HOSTED,
        samesite="strict",
        path="/api/account",
    )
    return {
        "role": actor["role"],
        "id": actor["id"],
        "expires_in": min(ACCESS_SECONDS, ttl),
        "token": token(
            UUID(actor["id"]),
            actor["role"],
            UUID(settings["fleet"]),
            ttl=min(ACCESS_SECONDS, ttl),
            session_id=family,
        ),
    }


def provision(c, settings):
    for actor in sorted(settings["users"].values(), key=lambda account: account["id"]):
        if "sample" in actor:
            continue
        capacity = 2 if actor["role"] == "rider" else None
        c.execute(
            """INSERT INTO actors(id,fleet,role,capacity) VALUES(%s,%s,%s,%s)
               ON CONFLICT (id) DO NOTHING""",
            (actor["id"], settings["fleet"], actor["role"], capacity),
        )
        if capacity:
            c.execute(
                "INSERT INTO slots SELECT %s::uuid,n FROM generate_series(1,%s) n ON CONFLICT DO NOTHING",
                (actor["id"], capacity),
            )


@router.post("/login")
def login(body: Login, req: Request, res: Response):
    email = body.email.casefold()
    limit("login", client_ip(req))
    settings = config()
    actor = find_account(settings, email)
    if actor and actor["role"] == "demo":
        verified = hmac.compare_digest(body.password.encode(), PUBLIC_CODE.encode())
    else:
        salt = bytes.fromhex(actor["salt"]) if actor else bytes(16)
        expected = bytes.fromhex(actor["hash"]) if actor else bytes(64)
        verified = hmac.compare_digest(digest(body.password, salt), expected)
    selected_role = "admin" if actor and actor["role"] == "demo" else actor and actor["role"]
    require(
        actor and verified and (body.role is None or body.role == selected_role),
        401,
        "INVALID_LOGIN",
        "Email, password or selected role is incorrect.",
    )
    family = uuid4()
    expires = datetime.now(UTC) + timedelta(days=REFRESH_DAYS)
    with db() as c:
        if actor["role"] != "demo":
            provision(c, settings)
        c.execute(
            "DELETE FROM browser_sessions WHERE id IN (SELECT id FROM browser_sessions WHERE expires_at<=clock_timestamp() LIMIT 20 FOR UPDATE SKIP LOCKED)"
        )
        c.execute(
            "INSERT INTO browser_sessions(id,email,version,expires_at) VALUES(%s,%s,%s,%s)",
            (family, email, actor["salt"], expires),
        )
        refresh = next_refresh(c, family)
    return issue(res, actor, settings, family, refresh, expires)


@router.post("/refresh")
def refresh(req: Request, res: Response):
    raw = req.cookies.get(COOKIE)
    require(raw, 401, "UNAUTHORIZED", "Sign in to continue.")
    key = refresh_digest(raw)
    settings = config()
    new = None
    with db() as c:
        family = one(
            c,
            """SELECT f.* FROM browser_sessions f JOIN browser_refresh_tokens r
                           ON r.family=f.id WHERE r.digest=%s FOR UPDATE OF f""",
            key,
        )
        if family and not family["revoked"] and family["expires_at"] > datetime.now(UTC):
            actor = find_account(settings, family["email"])
            spent = one(c, "SELECT spent FROM browser_refresh_tokens WHERE digest=%s", key)["spent"]
            if spent or not actor or actor["salt"] != family["version"]:
                c.execute("UPDATE browser_sessions SET revoked=true WHERE id=%s", (family["id"],))
            else:
                c.execute("UPDATE browser_refresh_tokens SET spent=true WHERE digest=%s", (key,))
                new = next_refresh(c, family["id"])
    require(new, 401, "UNAUTHORIZED", "Sign in to continue.")
    return issue(res, actor, settings, family["id"], new, family["expires_at"])


@router.post("/logout")
def logout(req: Request, res: Response):
    raw = req.cookies.get(COOKIE)
    if raw:
        with db() as c:
            c.execute(
                """UPDATE browser_sessions f SET revoked=true FROM browser_refresh_tokens r
                         WHERE r.family=f.id AND r.digest=%s""",
                (refresh_digest(raw),),
            )
    res.delete_cookie(COOKIE, httponly=True, secure=HOSTED, samesite="strict", path="/api/account")
    return {"ok": True}


@router.get("/session")
def current(context=Depends(session)):
    actor, _ = context
    return {"role": actor["role"], "id": actor["id"]}


@router.get("/restaurants")
def restaurants(context=Depends(session)):
    actor, settings = context
    require(actor["role"] == "customer", 403, "FORBIDDEN", "Use a customer account.")
    with db() as c:
        return {
            "restaurants": c.execute(
                "SELECT id,lat,lng, EXISTS(SELECT 1 FROM kitchens WHERE kitchens.id=actors.id) AS market FROM actors WHERE fleet=%s AND role='restaurant' AND lat IS NOT NULL ORDER BY id",
                (settings["fleet"],),
            ).fetchall()
        }


@router.post("/pickup")
def pickup(body: Point, context=Depends(session)):
    actor, _ = context
    require(actor["role"] == "restaurant", 403, "FORBIDDEN", "Use a restaurant account.")
    limit("status", actor["id"])
    with db() as c:
        c.execute(
            "UPDATE actors SET lat=%s,lng=%s WHERE id=%s AND role='restaurant'",
            (body.lat, body.lng, actor["id"]),
        )
    return {"ok": True}
