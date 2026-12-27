import os
import threading
import time
from dataclasses import dataclass
from uuid import UUID

import jwt
from dotenv import load_dotenv
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.concurrency import run_in_threadpool

load_dotenv()
_pool = None
_lock = threading.Lock()
EVAL = os.getenv("ENABLE_EVAL", "").lower() in ("true", "1")
HOSTED = os.getenv("VERCEL") == "1"
RADIUS = int(os.getenv("RADIUS_METERS", "3000"))
SURGE_RADIUS = int(os.getenv("SURGE_RADIUS_METERS", str(RADIUS * 2)))
SPEED = float(os.getenv("CITY_KMH", "22")) / 3.6
ISSUER = "opentomato"
AUD = "tomato-api"


def check_recent(c):
    """Verify a hosted connection at most once per second while it stays busy."""
    last = getattr(c, "_tomato_verified", None)
    if last is not None and not c.closed and time.monotonic() - last < 1.0:
        return
    ConnectionPool.check_connection(c)
    c._tomato_verified = time.monotonic()


def db():
    global _pool
    with _lock:
        if _pool is None:
            _pool = ConnectionPool(
                os.environ["DATABASE_URL"],
                min_size=0,
                max_size=int(os.getenv("POOL_SIZE", "6" if HOSTED else "20")),
                max_idle=40,
                timeout=12,
                kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
                open=True,
                check=check_recent if HOSTED else None,
            )
    return _pool.connection()


def one(c, sql, *args):
    return c.execute(sql, args).fetchone()


def standalone(sql, *args):
    """One atomic statement, no separate BEGIN/COMMIT or change to the pool default."""
    with db() as c:
        c.autocommit = True
        try:
            return one(c, sql, *args)
        finally:
            if not c.closed:
                c.autocommit = False


class Error(Exception):
    def __init__(self, status, code, message, *, retry_after=None):
        self.retry_after = retry_after
        self.status, self.code, self.message = status, code, message


def require(ok, status, code, message):
    if not ok:
        raise Error(status, code, message)


@dataclass(frozen=True)
class User:
    id: UUID
    role: str
    fleet: UUID
    exp: int
    browser: bool = False

    def check(self, *roles):
        require(self.role in roles, 403, "FORBIDDEN", "This role cannot perform that action.")

    def owns(self, order):
        return self.role == "admin" or (
            self.fleet == order["fleet"] and self.id == order[self.role + "_id"]
        )


def secret():
    key = os.environ["JWT_SECRET"]
    if len(key) < 32:
        raise RuntimeError("JWT_SECRET must have at least 32 characters.")
    if key == os.environ.get("WEBHOOK_SECRET"):
        raise RuntimeError("Use separate secrets for JWTs and payment webhooks.")
    return key


def token(uid, role, fleet, ttl=6 * 3600, *, session_id=None):
    now = int(time.time())
    payload = dict(
        sub=str(uid), role=role, fleet=str(fleet), iat=now, exp=now + ttl, iss=ISSUER, aud=AUD
    )
    if session_id:
        payload["sid"] = str(session_id)
    return jwt.encode(
        payload,
        secret(),
        algorithm="HS256",
    )


class BrowserSession(Exception):
    pass


def identity(credentials, *, browser_only=False, allow_browser=True):
    try:
        a = jwt.decode(
            credentials.credentials if credentials else "",
            secret(),
            algorithms=["HS256"],
            audience=AUD,
            issuer=ISSUER,
            options={"require": ["sub", "iat", "exp", "role", "fleet"]},
        )
        user = User(UUID(a["sub"]), a["role"], UUID(a["fleet"]), a["exp"], bool(a.get("sid")))
        sid = UUID(a["sid"]) if "sid" in a else None
        if browser_only:
            require(sid, 401, "UNAUTHORIZED", "Sign in to continue.")
        if sid:
            if not allow_browser:
                raise BrowserSession()
            from .accounts import verify_family

            actor, settings = verify_family(sid, user)
            if browser_only:
                return actor, settings
        user.check("admin", "customer", "restaurant", "rider")
        return user
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise Error(401, "UNAUTHORIZED", "Supply a valid, unexpired bearer token.")


bearer = HTTPBearer(auto_error=False)


async def auth(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    try:
        return identity(credentials, allow_browser=False)
    except BrowserSession:
        return await run_in_threadpool(identity, credentials)


def client_ip(req: Request):
    if HOSTED:
        return req.headers.get("x-vercel-forwarded-for", req.client.host).split(",")[0]
    return req.client.host
