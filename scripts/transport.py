"""Bounded hedged requests and deadline pacing for the black-box simulator."""

import asyncio
import math
import re
import time
from collections import Counter, defaultdict, deque

import aiohttp

CONNECTIONS = 36
TIMEOUT = aiohttp.ClientTimeout(total=30, sock_read=8)


def app_duration(headers):
    """Only trust a finite numeric app duration. A proxy may omit the metric."""
    for value in headers.getall("Server-Timing", []):
        match = re.search(r"(?:^|,)\s*app\s*;\s*dur=([0-9]+(?:\.[0-9]+)?)\s*(?:[,;]|$)", value)
        if match and math.isfinite(ms := float(match[1])):
            return ms
    return None


def percentile(values, fraction):
    """Nearest rank. The pacing window is bounded independently of fleet size."""
    if not values:
        return 0
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


class Pacer:
    """Reserve time for the complete chain from creation to a READY acknowledgement."""

    def __init__(self, orders, seconds, uniform=False):
        if orders < 1 or seconds <= 0 or not math.isfinite(seconds):
            raise ValueError("A positive order count and duration are required")
        self.orders = orders
        self.seconds = seconds
        self.uniform = uniform
        self.period = seconds / orders
        self.observed = deque(maxlen=64)

    def reserve(self):
        if self.uniform or not self.observed:
            return self.period
        p95 = percentile(self.observed, 0.95)
        # Add the observed spread for scheduling and network variation.
        return max(self.period, p95 + (p95 - percentile(self.observed, 0.5)))

    def delay(self, index, elapsed):
        if index == 0:
            return 0
        if self.uniform:
            return max(0, self.period * index - elapsed)
        remaining = self.orders - index
        interval = (self.seconds - elapsed - self.reserve()) / remaining
        # Don't turn a delayed admission into a burst of simultaneous orders.
        return max(self.period / 2, min(self.period, interval))


class Transport:
    """Bound concurrent requests. Reserve a small, independent pool for a single delayed duplicate."""

    def __init__(self, url, size=CONNECTIONS, *, hedge=True, fresh=False):
        if size < 1:
            raise ValueError("Pool size must be positive")
        self.base = url.rstrip("/") + "/api/"
        self.size = size
        self.fresh = fresh
        self.spares = size // 4 if hedge else 0
        self.capacity = asyncio.BoundedSemaphore(size - self.spares)
        self.tail = deque(maxlen=128)
        self.hedges = Counter()
        self.recoveries = Counter()
        self.hedge_sends = Counter()
        self.failures = Counter()
        self.started = time.monotonic()
        self.connections = Counter()
        self.wait = []
        self.connect = []
        self.response = []
        self.timing = defaultdict(list)
        self.errors = deque(maxlen=80)

    async def _open(self, session, ctx, params):
        ctx.trace_request_ctx.update(kind="fresh", connecting=time.monotonic())

    async def _connected(self, session, ctx, params):
        self.connect.append(time.monotonic() - ctx.trace_request_ctx["connecting"])

    async def _reuse(self, session, ctx, params):
        ctx.trace_request_ctx.update(kind="reused")

    async def _sent(self, session, ctx, params):
        ctx.trace_request_ctx["sent"] = time.monotonic()
        self.connections[ctx.trace_request_ctx["kind"]] += 1
        if session is not self.client:
            self.hedge_sends[ctx.trace_request_ctx["operation"]] += 1

    async def __aenter__(self):
        trace = aiohttp.TraceConfig()
        trace.on_connection_create_start.append(self._open)
        trace.on_connection_create_end.append(self._connected)
        trace.on_connection_reuseconn.append(self._reuse)
        trace.on_request_headers_sent.append(self._sent)

        def session(connector):
            return aiohttp.ClientSession(
                base_url=self.base,
                connector=connector,
                timeout=TIMEOUT,
                trace_configs=[trace],
                cookie_jar=aiohttp.DummyCookieJar(),
            )

        options = {"force_close": True} if self.fresh else {"keepalive_timeout": 8}
        self.client = session(aiohttp.TCPConnector(limit=self.size - self.spares, **options))
        if self.spares:
            self.recovery = session(aiohttp.TCPConnector(limit=self.spares, force_close=True))
        return self

    async def __aexit__(self, *exc):
        await self.client.close()
        if self.spares:
            await self.recovery.close()

    def threshold(self):
        # Let ordinary requests finish first. Measure network time after admission.
        return min(3.0, max(1.0, 4 * percentile(self.tail, 0.95)))

    async def request(self, method, path, operation, *, replayable=False, samples=None, **kwargs):
        before = time.monotonic()
        async with self.capacity:
            now = time.monotonic()
            self.wait.append(now - before)

            async def fetch(client):
                return await self._send(client, method, path, operation, before, now, kwargs, samples)

            if not replayable or not self.spares:
                return await fetch(self.client)
            first = asyncio.create_task(fetch(self.client))
            pending = [first]
            try:
                done, _ = await asyncio.wait(pending, timeout=self.threshold())
                if done:
                    return first.result()
                self.hedges[operation] += 1
                alternate = asyncio.create_task(fetch(self.recovery))
                pending.append(alternate)
                done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                # A failure of one socket must not cancel a viable request.
                for task in (first, alternate):
                    if task in done and task.exception() is None and 200 <= task.result()[0] < 300:
                        if task is alternate:
                            self.recoveries[operation] += 1
                        return task.result()
                if alternate in done and first not in done:
                    # A duplicate payment or transition can race a committed primary.
                    if alternate.exception() is None and alternate.result()[0] == 409:
                        return alternate.result()
                    return await first
                if first.exception() is None:
                    return first.result()
                return await alternate
            finally:
                for task in pending:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

    async def _send(self, client, method, path, operation, before, now, kwargs, samples):
        record = {"kind": "connecting", "operation": operation}
        try:
            async with client.request(method, path, trace_request_ctx=record, **kwargs) as res:
                content = await res.read()
                elapsed = time.monotonic() - record["sent"]
                self.response.append(elapsed)
                app_ms = app_duration(res.headers)
                if app_ms is not None:
                    self.timing[operation].append((app_ms, elapsed * 1000 - app_ms))
                if samples is not None:
                    samples.append(
                        dict(
                            operation=operation,
                            connection=record["kind"],
                            status=res.status,
                            app_ms=app_ms,
                            response_ms=round(elapsed * 1000, 1),
                        )
                    )
                if client is self.client:
                    self.tail.append(time.monotonic() - now)
                return res.status, res.headers.get("Retry-After"), content
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            self.failures[type(exc).__name__] += 1
            self.errors.append(
                dict(
                    operation=operation,
                    error=type(exc).__name__,
                    connection=record["kind"],
                    started_s=round(before - self.started, 3),
                    queue_ms=round((now - before) * 1000),
                    sent_s=round(record["sent"] - self.started, 3) if "sent" in record else None,
                    ended_s=round(time.monotonic() - self.started, 3),
                )
            )
            raise

    def report(self):
        return dict(
            force_fresh=self.fresh,
            timing_by_operation={
                op: dict(
                    samples=len(pairs),
                    app_p95_ms=round(percentile([a for a, _ in pairs], 0.95), 1),
                    outside_app_p95_ms=round(percentile([b for _, b in pairs], 0.95), 1),
                )
                for op, pairs in self.timing.items()
            },
            request_sends=dict(self.connections),
            pool_wait_p95_ms=round(1000 * percentile(self.wait, 0.95)),
            connect_p95_ms=round(1000 * percentile(self.connect, 0.95)),
            response_p95_ms=round(1000 * percentile(self.response, 0.95)),
            hedges_scheduled=dict(self.hedges),
            hedge_requests=dict(self.hedge_sends),
            attempt_failures=dict(self.failures),
            hedge_wins=dict(self.recoveries),
            recent_errors=list(self.errors),
        )
