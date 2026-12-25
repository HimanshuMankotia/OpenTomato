"""Provisioned browser accounts. Evaluator JWTs cannot start a browser session."""

import hashlib
import hmac
import json
import os
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from .core import HOSTED, client_ip, db, require, secret, token
from .limits import limit
from .models import Body, Point

router = APIRouter(prefix="/api/account", tags=["Accounts"])
COOKIE = "tomato_account"
TTL = 7200


class Login(Body):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=1, max_length=128)


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024)


def config():
    return json.loads(os.getenv("WEB_ACCOUNTS", "{}"))


def session(req: Request):
    try:
        claim = jwt.decode(
            req.cookies.get(COOKIE, ""),
            secret(),
            algorithms=["HS256"],
            audience="tomato-browser",
            options={"require": ["exp", "sub"]},
        )
        settings = config()
        user = settings["users"][claim["sub"]]
        require(claim.get("version") == user["salt"], 401, "UNAUTHORIZED", "Sign in to continue.")
        return user, settings
    except (jwt.InvalidTokenError, KeyError):
        require(False, 401, "UNAUTHORIZED", "Sign in to continue.")


@router.post("/login")
def login(body: Login, req: Request, res: Response):
    import time

    email = body.email.casefold()
    limit("login", client_ip(req))
    settings = config()
    users = settings.get("users", {})
    known = users.get(email)
    salt = bytes.fromhex(known["salt"]) if known else bytes(16)
    expected = bytes.fromhex(known["hash"]) if known else bytes(64)
    require(
        hmac.compare_digest(digest(body.password, salt), expected) and known,
        401,
        "INVALID_LOGIN",
        "Email or password is incorrect.",
    )
    with db() as c:
        for actor in sorted(users.values(), key=lambda account: account["id"]):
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
    expires = int(time.time()) + TTL
    signed = jwt.encode(
        {"sub": email, "version": known["salt"], "aud": "tomato-browser", "exp": expires},
        secret(),
        algorithm="HS256",
    )
    res.set_cookie(COOKIE, signed, max_age=TTL, httponly=True, secure=HOSTED, samesite="strict")
    return {"role": known["role"]}


@router.post("/logout")
def logout(res: Response):
    res.delete_cookie(COOKIE, httponly=True, secure=HOSTED, samesite="strict")
    return {"ok": True}


@router.get("/session")
def current(context=Depends(session)):
    actor, settings = context
    return {
        "role": actor["role"],
        "id": actor["id"],
        "token": token(UUID(actor["id"]), actor["role"], UUID(settings["fleet"]), ttl=900)
        if actor["role"] != "admin"
        else None,
    }


@router.get("/restaurants")
def restaurants(context=Depends(session)):
    actor, settings = context
    require(actor["role"] == "customer", 403, "FORBIDDEN", "Use a customer account.")
    with db() as c:
        return {
            "restaurants": c.execute(
                "SELECT id,lat,lng FROM actors WHERE fleet=%s AND role='restaurant' AND lat IS NOT NULL ORDER BY id",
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
