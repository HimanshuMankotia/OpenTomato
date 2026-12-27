"""Deterministic scheduler checks and real sockets against an isolated local test server."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from aiohttp import web

from scripts.transport import Pacer, Transport


def test_uniform_control_and_latency_budget():
    control = Pacer(300, 120, uniform=True)
    deadline = Pacer(300, 120)
    assert control.delay(299, 0) == pytest.approx(119.6)
    for pacer in (control, deadline):
        pacer.observed.extend([1.2] * 64)

    def admissions(pacer):
        elapsed = 0
        for index in range(pacer.orders):
            elapsed += pacer.delay(index, elapsed)
            yield elapsed

    original, adjusted = list(admissions(control)), list(admissions(deadline))
    assert len(adjusted) == 300 and adjusted[0] == 0
    assert all(b > a for a, b in zip(adjusted, adjusted[1:]))
    assert original[-1] + 1.2 == pytest.approx(120.8)
    assert adjusted[-1] + 1.2 == pytest.approx(120)


def test_recent_latency_overrides_old_spikes_and_no_burst_after_stall():
    pacer = Pacer(300, 120)
    pacer.observed.extend([2.0] * 55 + [3.0] * 9)
    assert pacer.reserve() == pytest.approx(4.0)
    pacer.observed.extend([0.05] * 64)
    assert pacer.reserve() == pytest.approx(0.4)
    assert pacer.delay(290, 125) == pytest.approx(0.2)
    assert Pacer(1, 0.5).delay(0, 0) == 0
    with pytest.raises(ValueError):
        Pacer(0, 5)


@asynccontextmanager
async def serve(handler):
    app = web.Application()
    app.router.add_route("*", "/api/probe", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        yield f"http://127.0.0.1:{runner.addresses[0][1]}"
    finally:
        await runner.cleanup()


def test_slow_replayable_request_uses_one_fresh_copy_with_same_payload():
    async def scenario():
        requests = []

        async def handler(request):
            requests.append(
                (request.headers["Idempotency-Key"], await request.read(), request.transport)
            )
            if len(requests) == 1:
                await asyncio.sleep(0.4)
            return web.Response(body=b"ok")

        async with serve(handler) as url, Transport(url, size=4) as pool:
            pool.threshold = lambda: 0.08
            result = await pool.request(
                "POST",
                "probe",
                "create_order",
                replayable=True,
                headers={"Idempotency-Key": "same"},
                data=b"order",
            )
            assert result == (200, None, b"ok")
            assert len(requests) == 2 and requests[0][:2] == requests[1][:2]
            assert requests[0][-1] is not requests[1][-1]
            assert pool.hedges == pool.recoveries == {"create_order": 1}
            assert "same" not in str(pool.report())

    asyncio.run(scenario())


def test_late_duplicate_cannot_discard_a_good_primary_and_provisioning_is_single():
    async def scenario():
        seen = []

        async def handler(request):
            seen.append(request.transport)
            if len(seen) == 2:
                return web.Response(status=503)
            await asyncio.sleep(0.18)
            return web.Response(body=b"done")

        async with serve(handler) as url, Transport(url, size=4) as pool:
            pool.threshold = lambda: 0.06
            assert (await pool.request("GET", "probe", "offers", replayable=True))[2] == b"done"
            assert (await pool.request("POST", "probe", "other"))[2] == b"done"
            assert len(seen) == 3 and pool.hedges == {"offers": 1} and not pool.recoveries

    asyncio.run(scenario())


def test_timeout_is_recorded_and_releases_permit(monkeypatch):
    import aiohttp

    from scripts import transport

    async def scenario():
        entered = False

        async def handler(request):
            nonlocal entered
            if not entered:
                entered = True
                await asyncio.sleep(0.5)
            return web.Response(body=b"ok")

        monkeypatch.setattr(transport, "TIMEOUT", aiohttp.ClientTimeout(total=2, sock_read=0.15))
        async with serve(handler) as url, Transport(url, size=1) as pool:
            with pytest.raises(TimeoutError):
                await pool.request("GET", "probe", "check")
            assert (await pool.request("GET", "probe", "check"))[0] == 200
            report = pool.report()
            assert report["request_sends"]["fresh"] == 2
            assert report["recent_errors"][0]["operation"] == "check"
            assert report["recent_errors"][0]["sent_s"] is not None
            assert "probe" not in str(report)

    asyncio.run(scenario())


def test_fresh_connection_control_and_timing_omit_sensitive_headers():
    async def scenario():
        timings = iter(["edge;dur=1, app;dur=0.1", "app;dur=invalid"])

        async def handler(request):
            return web.Response(headers={"Server-Timing": next(timings), "X-Private": "private"})

        async with serve(handler) as url, Transport(url, hedge=False, fresh=True) as pool:
            samples = []
            for _ in range(2):
                await pool.request("GET", "probe", "offers", samples=samples)
            report = pool.report()
            assert report["request_sends"] == {"fresh": 2}
            assert [s["app_ms"] for s in samples] == [0.1, None]
            assert report["timing_by_operation"]["offers"]["samples"] == 1
            assert "private" not in str((samples, report))

    asyncio.run(scenario())


def test_admission_never_exceeds_capacity():
    async def scenario():
        busy = peak = 0

        async def handler(request):
            nonlocal busy, peak
            busy += 1
            peak = max(peak, busy)
            await asyncio.sleep(0.05)
            busy -= 1
            return web.Response(body=b"ok")

        async with serve(handler) as url, Transport(url, size=3) as pool:
            await asyncio.gather(*(pool.request("GET", "probe", "check") for _ in range(15)))
            assert peak == 3
            assert pool.report()["pool_wait_p95_ms"] > 0

    asyncio.run(scenario())


def test_hedges_require_known_replay_semantics():
    from scripts.simulate import replay_safe

    assert not replay_safe("eval/actors", {}, {}, None)
    assert not replay_safe("orders", {}, {}, None)
    assert replay_safe("orders", {"Idempotency-Key": "same"}, {}, None)
    assert not replay_safe("payments/webhook", {}, None, b"body")
    assert replay_safe("payments/webhook", {"X-Signature": "signed"}, None, b"body")
    assert not replay_safe("riders/x/location", {}, {"lat": 1}, None)
    assert replay_safe("riders/x/location", {}, {"captured_at": "same"}, None)
    assert not replay_safe("orders/x/status", {}, {"status": "CANCELLED"}, None)
    assert not replay_safe("future/endpoint", {}, None, None)
