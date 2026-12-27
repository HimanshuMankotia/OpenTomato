"""Single FastAPI entrypoint. Consumers are discovered separately from pyproject.toml."""

import asyncio
import json
import logging
import time
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from scripts.migrate import migration_files
from tomato import accounts, dispatch, market, orders, support, tracking
from tomato.core import EVAL, HOSTED, Error, auth, client_ip, db, require
from tomato.limits import limit, optional_work
from tomato.models import (
    Actors,
    Ask,
    Create,
    Credentials,
    Failure,
    Offer,
    OfferRef,
    OrderView,
    Payment,
    Ping,
    SupportReply,
    Update,
)

app = FastAPI(
    title="OpenTomato",
    version="1.0.0",
    description="""Queue-driven delivery. Start with /api/eval/actors.
Use Authorize to switch bearer tokens. Amounts are decimal currency units. Each test cohort is isolated.
Sign the original webhook bytes with HMAC-SHA256 over timestamp + '.' + body. See README for an executable walkthrough.""",
    responses={n: {"model": Failure} for n in [401, 403, 404, 409, 422, 429, 503]},
)
log = logging.getLogger("tomato")
required_migrations = frozenset(file.name for file in migration_files())
app.include_router(accounts.router)
app.include_router(market.router)


def failure(req, status, code, message):
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": req.state.rid}}, status_code=status
    )


@app.middleware("http")
async def trace(req: Request, call_next):
    started = time.perf_counter()
    req.state.rid = uuid4().hex
    try:
        if int(req.headers.get("content-length", "0")) > 131072:
            return failure(req, 413, "TOO_LARGE", "Body exceeds 128 KiB.")
        res = await call_next(req)
    except Exception as exc:
        log.error("Request %s failed: %s", req.state.rid, type(exc).__name__)
        res = failure(req, 503, "UNAVAILABLE", "Service unavailable. Retry with the same key.")
    res.headers["X-Request-ID"] = req.state.rid
    if req.url.path.startswith("/api/"):
        res.headers["Cache-Control"] = "private, no-store, no-transform"
        # Stop at response headers. Long-lived tracking streams continue afterwards.
        elapsed = (time.perf_counter() - started) * 1000
        res.headers["Server-Timing"] = f"app;dur={elapsed:.1f}"
    return res


@app.exception_handler(Error)
async def domain_error(req, exc):
    res = failure(req, exc.status, exc.code, exc.message)
    if exc.retry_after:
        res.headers["Retry-After"] = str(exc.retry_after)
    return res


@app.exception_handler(HTTPException)
async def http_error(req, exc):
    return failure(req, exc.status_code, "HTTP_ERROR", str(exc.detail))


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    issue = exc.errors()[0]
    return failure(req, 422, "INVALID_INPUT", ".".join(map(str, issue["loc"])) + " — " + issue["msg"])


@app.get("/api/health", tags=["Operations"])
def health():
    with db() as c:
        installed = {row["version"] for row in c.execute("SELECT version FROM tomato_schema")}
    return {"ok": bool(required_migrations) and required_migrations <= installed, "evaluation": EVAL}


@app.post("/api/eval/actors", tags=["Evaluation"], response_model=Credentials)
def create_actors(body: Actors, req: Request):
    """Provision an isolated fleet. Riders become available on their first GPS ping."""
    require(EVAL, 404, "DISABLED", "Evaluation is disabled.")
    limit("eval", client_ip(req))
    with db() as c:
        return orders.actors(c, body)


@app.post(
    "/api/orders",
    tags=["Orders"],
    response_model=OrderView,
    status_code=201,
    responses={200: {"model": OrderView}},
)
def create(
    body: Create,
    response: Response,
    key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
    u=Depends(auth),
):
    require(key.strip(), 422, "INVALID_KEY", "A non-blank idempotency key is required.")
    row, new = orders.create(u, body, key)
    if new:
        return tracking.render(row)
    response.status_code = 200
    return read_order(row["id"], u)


@app.post("/api/orders/{id}/status", tags=["Orders"], response_model=OrderView)
def change(id: UUID, body: Update, u=Depends(auth)):
    if body.status == "ACCEPTED" and u.role == "restaurant":
        accepted = orders.accept_paid(u, id)
        if accepted:
            return tracking.render(accepted)
    else:
        limit("status", u.id)
    with db() as c:
        if body.status == "READY" and u.role == "restaurant":
            updated = orders.ready_if_accepted(c, u, id)
            if updated:
                return tracking.render(updated)
        updated = orders.transition(c, u, id, body.status)
        if updated is not None:
            return tracking.render(updated)
        return tracking.snapshot(c, u, id)[0]


@app.get("/api/orders/{id}", tags=["Orders"], response_model=OrderView)
def get(id: UUID, u=Depends(auth)):
    limit("details", u.id)
    return read_order(id, u)


def read_order(id, u):
    with db() as c:
        return tracking.snapshot(c, u, id)[0]


@app.get("/api/orders/{id}/dispatch", tags=["Operations"])
def explain(id: UUID, u=Depends(auth)):
    """Decision at last search or offer, plus current shared route and actual phase times."""
    limit("details", u.id)
    with db() as c:
        return tracking.explain(c, u, id)


@app.get("/api/orders", tags=["Orders"])
def listing(u=Depends(auth)):
    """Last 100 orders visible to the calling actor."""
    limit("details", u.id)
    with db() as c:
        return {
            "orders": c.execute(
                """SELECT id,restaurant_id,rider_id,status,total,paid,created_at,updated_at
            FROM orders WHERE %s OR customer_id=%s OR restaurant_id=%s OR rider_id=%s
            ORDER BY created_at DESC LIMIT 100""",
                (u.role == "admin", u.id, u.id, u.id),
            ).fetchall()
        }


@app.post(
    "/api/payments/webhook",
    tags=["Payments"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": Payment.model_json_schema()
                    | {
                        "properties": {
                            "id": {"type": "string"},
                            "type": {"const": "payment.succeeded"},
                            "data": Payment.model_json_schema()["$defs"]["PaymentData"],
                        }
                    }
                }
            },
        }
    },
)
async def payment(req: Request, signature: str = Header("", alias="X-Signature")):
    """Use t=<unix seconds>,v1=<hex digest>. The freshness window is 300 seconds."""
    p = orders.verify(await req.body(), signature)

    return await run_in_threadpool(orders.pay, p)


@app.post("/api/payments/eval/{id}", tags=["Evaluation"])
def checkout(id: UUID, u=Depends(auth)):
    """User-triggered test provider. Signs an owned order and runs the same verifier and transaction."""
    import hmac
    import os

    require(EVAL, 404, "DISABLED", "Evaluation is disabled.")
    u.check("customer")
    limit("order", u.id)
    with db() as c:
        o, _ = tracking.snapshot(c, u, id)
        raw = json.dumps(
            {
                "type": "payment.succeeded",
                "id": str(uuid4()),
                "data": {"order_id": str(id), "amount": o["total"]},
            }
        ).encode()
        t = str(int(time.time()))
        digest = hmac.new(
            os.environ["WEBHOOK_SECRET"].encode(), t.encode() + b"." + raw, "sha256"
        ).hexdigest()
    return orders.pay(orders.verify(raw, f"t={t},v1={digest}"))


def rider(u, id):
    u.check("rider")
    require(u.id == id, 403, "FORBIDDEN", "Use your own rider ID.")


@app.post("/api/riders/{id}/location", tags=["Riders"])
def location(id: UUID, body: Ping, u=Depends(auth)):
    rider(u, id)
    with db() as c:
        return tracking.ping(c, u, body)


@app.get("/api/riders/{id}/offers", tags=["Riders"], response_model=dict[str, list[Offer | OfferRef]])
def offers(id: UUID, details: bool = False, u=Depends(auth)):
    """Default evaluation contract. Request details for pickup, expiry, distance and batching."""
    rider(u, id)
    if not details:
        return {"offers": dispatch.poll(id)}
    limit("offers", u.id)
    with db() as c:
        return {
            "offers": c.execute(
                """SELECT f.id AS offer_id,order_id,expires_at,distance_m,surge,
            CASE WHEN EXISTS (SELECT FROM offers partner JOIN orders po ON po.id=partner.order_id
                WHERE partner.order_id=f.batch_with AND partner.rider_id=f.rider_id
                  AND po.status='READY' AND partner.created_at<=f.created_at
                  AND (partner.state='ACCEPTED' OR (partner.state='PENDING' AND partner.expires_at>clock_timestamp())))
                THEN f.batch_with END AS batch_with,
            json_build_object('lat',o.pickup_lat,'lng',o.pickup_lng) AS pickup
            FROM offers f JOIN orders o ON o.id=f.order_id JOIN locations l ON l.rider_id=f.rider_id
            WHERE f.rider_id=%s AND state='PENDING' AND expires_at>clock_timestamp()
            AND l.seen>clock_timestamp()-interval '60 seconds' ORDER BY expires_at""",
                (id,),
            ).fetchall()
        }


@app.post("/api/riders/{id}/offers/{offerId}/accept", tags=["Riders"], response_model=OrderView)
def accept(id: UUID, offerId: UUID, u=Depends(auth)):
    rider(u, id)
    limit("accept", u.id)
    with db() as c:
        oid = dispatch.accept(c, id, offerId)
        return tracking.snapshot(c, u, oid)[0]


@app.get(
    "/api/orders/{id}/track",
    tags=["Tracking"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def track(id: UUID, req: Request, u=Depends(auth)):
    """Bearer-authenticated SSE. Every connection starts with a full snapshot including history."""
    u.check("customer", "admin")
    await run_in_threadpool(limit, "track", u.id)
    first = await run_in_threadpool(read_order, id, u)

    async def stream():
        current = first
        previous = None
        last_sent = start = time.monotonic()
        while time.monotonic() - start < 50 and time.time() < u.exp:
            payload = json.dumps(jsonable_encoder(current), separators=(",", ":"))
            if previous != payload:
                kind = "snapshot" if previous is None else "update"
                yield f"event: {kind}\nid: {current['timeline'][-1]['id']}\ndata: {payload}\n\n"
                previous = payload
                last_sent = time.monotonic()
            elif time.monotonic() - last_sent > 12:
                yield ": keep-alive\n\n"
                last_sent = time.monotonic()
            if current["status"] in ("DELIVERED", "CANCELLED") or await req.is_disconnected():
                return
            await asyncio.sleep(0.8)
            current = await run_in_threadpool(read_order, id, u)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@app.post("/api/support/ask", tags=["Support"], response_model=SupportReply)
def ask(body: Ask, u=Depends(auth)):
    u.check("customer", "admin")
    with optional_work():
        limit("support", u.id)
        with db() as c:
            tracking.snapshot(c, u, body.order_id)
        return support.answer(u, body.order_id, body.question)


@app.get("/api/ops/delays", tags=["Operations"])
def delays(u=Depends(auth)):
    u.check("admin")
    with optional_work():
        limit("analytics", u.id)
        with db() as c:
            result = []
            for row in c.execute(
                "SELECT id FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED') ORDER BY created_at LIMIT 100"
            ):
                s, o = tracking.snapshot(c, u, row["id"])
                result.append(
                    {
                        "id": s["id"],
                        "status": s["status"],
                        "surge": s["surge"],
                        "delay_reason": tracking.classify(s, o),
                    }
                )
            return {"orders": result}


@app.get("/api/area", tags=["Tracking"])
def area(req: Request):
    """Optional coarse viewport hint. Never saved or used as a GPS fix."""
    if HOSTED:
        try:
            return {
                "lat": float(req.headers["x-vercel-ip-latitude"]),
                "lng": float(req.headers["x-vercel-ip-longitude"]),
            }
        except (KeyError, ValueError):
            pass
    return {}


@app.get("/api/ops/coverage/{id}", tags=["Operations"])
def coverage(id: UUID, u=Depends(auth)):
    """Read-only staffing advice around an order pickup. Admin only."""
    from tomato.coverage import recommend

    u.check("admin")
    with optional_work():
        limit("analytics", u.id)
        with db() as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            _, order = tracking.snapshot(c, u, id)
            return recommend(c, order)


@app.get("/api/eval/comparison", tags=["Evaluation"])
def comparison(
    req: Request,
    seed: int = Query(42, ge=0, le=999999),
    scenario: str = Query("rush", pattern="^(rush|steady|opposite)$"),
    credentials=Depends(accounts.bearer),
):
    """Replay three policies on identical synthetic inputs. Wait and delivery are in minutes."""
    from tomato.comparison import compare

    require(EVAL, 404, "DISABLED", "Evaluation is disabled.")
    if accounts.config().get("users"):
        actor, _ = accounts.session(credentials)
        require(actor["role"] in ("admin", "demo"), 403, "FORBIDDEN", "Use an admin account.")
    with optional_work():
        limit("comparison", client_ip(req))
        return compare(seed, scenario)


if not HOSTED:
    app.mount("/", StaticFiles(directory="public", html=True), name="website")
