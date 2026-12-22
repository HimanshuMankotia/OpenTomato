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
                check=ConnectionPool.check_connection if HOSTED else None,
            )
    return _pool.connection()


def one(c, sql, *args):
    return c.execute(sql, args).fetchone()


def event(c, oid, kind):
    c.execute("INSERT INTO events(order_id,event) VALUES(%s,%s)", (oid, kind))


class Error(Exception):
    def __init__(self, status, code, message):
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


def token(uid, role, fleet, ttl=6 * 3600):
    now = int(time.time())
    return jwt.encode(
        dict(sub=str(uid), role=role, fleet=str(fleet), iat=now, exp=now + ttl, iss=ISSUER, aud=AUD),
        secret(),
        algorithm="HS256",
    )


def auth(credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    try:
        a = jwt.decode(
            credentials.credentials if credentials else "",
            secret(),
            algorithms=["HS256"],
            audience=AUD,
            issuer=ISSUER,
            options={"require": ["sub", "iat", "exp", "role", "fleet"]},
        )
        u = User(UUID(a["sub"]), a["role"], UUID(a["fleet"]), a["exp"])
        u.check("admin", "customer", "restaurant", "rider")
        return u
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise Error(401, "UNAUTHORIZED", "Supply a valid, unexpired bearer token.")


def limit(c, key, maximum):
    row = one(
        c,
        """INSERT INTO rate_windows VALUES(%s,now(),1)
        ON CONFLICT(bucket) DO UPDATE SET
        hits=CASE WHEN rate_windows.start_at<=now()-interval '1 minute' THEN 1 ELSE rate_windows.hits+1 END,
        start_at=CASE WHEN rate_windows.start_at<=now()-interval '1 minute' THEN now() ELSE rate_windows.start_at END
        RETURNING hits""",
        key,
    )
    require(row["hits"] <= maximum, 429, "RATE_LIMITED", "Too many requests. Retry in a minute.")


def client_ip(req: Request):
    if HOSTED:
        return req.headers.get("x-vercel-forwarded-for", req.client.host).split(",")[0]
    return req.client.host
