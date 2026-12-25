// A browser client of the normal order, queue and tracking APIs.
// Only scenario inputs and actor actions are generated here.
export const scenarios = {
  delivery: {
    name: "Full delivery",
    short: "Kitchen to door",
    intro:
      "Follow one paid order through dispatch, collection and customer support.",
    steps: [
      "Order placed",
      "Payment verified",
      "Kitchen ready",
      "Rider assigned",
      "Picked up",
      "Support answered",
      "Delivered",
    ],
  },
  expiry: {
    name: "Offer timeout",
    short: "Second chance",
    intro:
      "Let the nearest rider miss a real offer, try a late acceptance and watch the next rider take over.",
    steps: [
      "Paid & ready",
      "First offer",
      "Offer expired",
      "Late claim rejected",
      "Next rider assigned",
      "Delivered",
    ],
  },
  capacity: {
    name: "Capacity race",
    short: "Three orders",
    intro:
      "Release three orders together. See who wins the two slots and how the waiting order gets a turn.",
    steps: [
      "Orders ready together",
      "Slots filled",
      "Waiting order verified",
      "First slot released",
      "Waiting order assigned",
      "All delivered",
    ],
  },
  batch: {
    name: "Smart batch",
    short: "Two drops",
    intro:
      "Compare two independent trips with a confirmed shared route. Check both delivery time margins.",
    steps: [
      "Both orders ready",
      "Both assigned",
      "Shared route confirmed",
      "Both pickups",
      "First stop",
      "Both delivered",
    ],
  },
};

export class DemoError extends Error {}
function verify(condition, message) {
  if (!condition) throw new DemoError(message);
}
const random = () => crypto.getRandomValues(new Uint32Array(1))[0] / 2 ** 32;
function offset(point, metres, angle) {
  const degree = (Math.PI * 6371000) / 180;
  return {
    lat: point.lat + (Math.sin(angle) * metres) / degree,
    lng:
      point.lng +
      (Math.cos(angle) * metres) /
        (degree * Math.cos((point.lat * Math.PI) / 180)),
  };
}

export function inputs(mode, near) {
  // Local metre offsets keep generated trips short and away from map edges.
  // The race uses divergent trips so it cannot depend on a shared route.
  const angle = (random() - 0.5) * 1.25;
  const length = 900 + random() * 380;
  const count = mode === "capacity" ? 3 : mode === "batch" ? 2 : 1;
  const drops = Array.from({ length: count }, (_, i) =>
    mode === "batch"
      ? offset(near, length * (i ? 1 : 0.52 + random() * 0.16), angle)
      : offset(near, length, angle + (i * 2 * Math.PI) / count),
  );
  if (mode === "batch" && random() < 0.5) drops.reverse();
  const starts = Array.from({ length: mode === "expiry" ? 2 : 1 }, (_, i) =>
    offset(
      near,
      length * (i ? 0.57 : 0.33),
      angle + Math.PI + (i ? -0.8 : 0.12),
    ),
  );
  return { near, drops, starts };
}

export class Run {
  constructor(mode, layout, emit) {
    this.mode = mode;
    this.layout = layout;
    this.emit = emit;
    this.abort = new AbortController();
    this.signal = this.abort.signal;
    this.start = performance.now();
    this.focus = 0;
    this.orders = [];
    this.peak = 0;
    this.completed = 0;
    this.expiry = null;
  }
  get age() {
    return (performance.now() - this.start) / 1000;
  }
  stop() {
    this.abort.abort();
  }
  async wait(ms) {
    this.signal.throwIfAborted();
    await new Promise((resolve, reject) => {
      const abort = () => {
        clearTimeout(timer);
        reject(this.signal.reason);
      };
      const timer = setTimeout(() => {
        this.signal.removeEventListener("abort", abort);
        resolve();
      }, ms);
      this.signal.addEventListener("abort", abort, { once: true });
    });
  }
  async until(test, seconds, failure, interval = 140) {
    const end = this.age + seconds;
    while (this.age < end) {
      this.signal.throwIfAborted();
      const value = await test();
      if (value) return value;
      await this.wait(interval);
    }
    throw new DemoError(failure);
  }
  log(type, what, result = "") {
    this.emit("log", { type, what, result, at: this.age });
  }
  proof(message) {
    this.log("CHECK", message);
    this.emit("proof", message);
  }
  step(index, title, detail) {
    this.emit("step", { index, title, detail, age: this.age });
  }
  async request(path, actor, body, options = {}) {
    // A lost response doesn't mean a failed transaction. Retry a read, a
    // keyed checkout, a claim on the same offer or a repeat position once.
    // Never automatically create another fleet or issue another payment.
    for (let attempt = 0; attempt <= 1; attempt++) {
      this.signal.throwIfAborted();
      try {
        return await this.exchange(path, actor, body, options, attempt);
      } catch (error) {
        this.signal.throwIfAborted();
        if (options.stream || error instanceof DemoError) throw error;
        if (!["TypeError", "TimeoutError", "AbortError"].includes(error.name))
          throw error;
        if (options.confirm) {
          const view = await options.confirm();
          if (view) {
            this.log(
              "CHECK",
              "Recovered committed " +
                (body.status || "payment") +
                " from the customer’s order",
            );
            return view;
          }
        }
        const safe =
          !body ||
          options.key ||
          body.status ||
          path.endsWith("/accept") ||
          path.endsWith("/location") ||
          path === "support/ask";
        if (!safe || attempt)
          throw new DemoError(
            "Could not confirm the last request. Check your connection before restarting.",
          );
        this.log(
          "RETRY",
          "Connection lost · one more attempt with the same input",
        );
        await this.wait(350);
      }
    }
  }
  async exchange(path, actor, body, options, attempt) {
    const method = body ? "POST" : "GET",
      start = performance.now();
    const headers = {};
    if (actor) headers.Authorization = "Bearer " + actor.token;
    if (body) headers["Content-Type"] = "application/json";
    if (options.key) headers["Idempotency-Key"] = options.key;
    const signal = AbortSignal.any([
      this.signal,
      AbortSignal.timeout(
        options.stream
          ? 65000
          : path === "eval/actors"
            ? 15000
            : attempt
              ? 9500
              : 6500,
      ),
    ]);
    const label =
      "/api/" + path.split("?")[0].replace(/[0-9a-f-]{36}/gi, ":id");
    let res;
    try {
      res = await fetch("/api/" + path, {
        method,
        body: JSON.stringify(body),
        headers,
        signal,
        cache: "no-store",
        redirect: "error",
      });
    } catch (error) {
      if (!this.signal.aborted) this.log(method, label, "Disconnected");
      throw error;
    }
    this.signal.throwIfAborted();
    this.log(
      method,
      label,
      `${res.status} · ${Math.round(performance.now() - start)} ms`,
    );
    if (res.status === 429) {
      const seconds = Number(res.headers.get("retry-after"));
      throw new DemoError(
        seconds > 0
          ? `Request limit reached. Retry in ${seconds} seconds.`
          : "Request limit reached. Try again shortly.",
      );
    }
    if (options.stream && res.ok) return res;
    const data = await res.json();
    if (attempt && res.status === 409 && options.confirm) {
      // The first status change may have committed between read and retry.
      const view = await options.confirm();
      if (view) return view;
    }
    if (options.late) {
      verify(
        res.status === 409 && data.error?.code === "OFFER_EXPIRED",
        "Late acceptance did not return the expected expiry conflict.",
      );
      return res.status;
    }
    verify(
      res.ok,
      `${method} ${label} returned ${res.status}. Check service availability before retrying.`,
    );
    return data;
  }
  async track(order) {
    // Independent streams reconnect with a full snapshot. Only this stream
    // updates ETA and the assigned rider marker, never a tweened timer.
    let failures = 0;
    while (!this.signal.aborted) {
      let reader;
      try {
        const res = await this.request(
          `orders/${order.id}/track`,
          order.customer,
          undefined,
          { stream: true },
        );
        reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        while (!this.signal.aborted) {
          const { done, value } = await reader.read();
          if (done || this.signal.aborted) break;
          buffer += value;
          const frames = buffer.split("\n\n");
          buffer = frames.pop();
          for (const frame of frames) {
            const payload = frame
              .split("\n")
              .find((line) => line.startsWith("data: "));
            if (!payload) continue;
            const current = JSON.parse(payload.slice(6));
            const prior = order.live;
            if (
              current.id !== order.id ||
              current.timeline.at(-1).id < (prior?.timeline.at(-1).id ?? 0)
            )
              continue;
            if (
              prior?.rider_location &&
              current.rider_location &&
              Date.parse(current.rider_location.last_seen) <
                Date.parse(prior.rider_location.last_seen)
            )
              continue;
            order.live = current;
            order.connected = true;
            failures = 0;
            this.log(
              "SSE",
              `${order.label} · ${current.status} · ${current.dispatch_status}`,
              current.eta_seconds == null ? "" : `ETA ${current.eta_seconds}s`,
            );
            this.emit("stream", order);
            if (["DELIVERED", "CANCELLED"].includes(current.status)) return;
          }
        }
      } catch (error) {
        if (this.signal.aborted) return;
        if (error instanceof DemoError) throw error;
      } finally {
        if (reader) await reader.cancel().catch(() => {});
      }
      if (this.signal.aborted) return;
      order.connected = false;
      this.emit("stream", order);
      this.log("SSE", order.label + " · reconnecting");
      verify(
        ++failures <= 4,
        "Tracking did not recover. Verify the connection before restarting.",
      );
      await this.wait(500 * failures);
    }
  }
  status(order, actor, status) {
    return this.request(
      `orders/${order.id}/status`,
      actor,
      { status },
      {
        confirm: async () => {
          const view = await this.read(order);
          return view.id === order.id && view.status === status ? view : null;
        },
      },
    );
  }
  read(order) {
    return this.request(`orders/${order.id}`, order.customer);
  }
  async ping(index, point) {
    const rider = this.riders[index];
    const result = await this.request(
      `riders/${rider.id}/location`,
      rider,
      point,
    );
    verify(result.updated, "The server rejected a simulated rider position.");
    this.positions[index] = point;
    if (!this.orders.some((order) => order.rider === index))
      this.emit("position", { index, point });
    return result.last_seen;
  }
  async prepare() {
    const { near, drops, starts } = this.layout;
    const fleet = await this.request("eval/actors", null, {
      riders: starts.length,
      restaurants: 1,
      customers: drops.length,
      near,
      rider_capacity: 2,
    });
    this.riders = fleet.riders;
    this.positions = [];
    this.shop = fleet.restaurants[0];
    this.orders = await Promise.all(
      drops.map(async (delivery, index) => {
        const customer = fleet.customers[index];
        const order = await this.request(
          "orders",
          customer,
          {
            restaurant_id: this.shop.id,
            total: 100 + Math.floor(random() * 400),
            delivery,
          },
          { key: crypto.randomUUID() },
        );
        verify(
          order.status === "PLACED",
          "The server did not confirm checkout.",
        );
        return {
          index,
          label: "Order " + String.fromCharCode(65 + index),
          id: order.id,
          total: order.total,
          customer,
          delivery: order.delivery,
        };
      }),
    );
    this.emit("stats");
    for (const o of this.orders)
      this.track(o).catch((error) => {
        if (!this.signal.aborted) {
          this.trackingError = error;
          this.stop();
        }
      });
    if (this.mode === "delivery") {
      this.step(
        1,
        "Order placed",
        `The test provider will sign the ₹${this.orders[0].total} payment on the server.`,
      );
      await this.wait(1150);
    }
    await Promise.all(
      this.orders.map(async (o) => {
        const receipt = await this.request(
          `payments/eval/${o.id}`,
          o.customer,
          {},
          {
            confirm: async () => {
              const view = await this.read(o);
              return view.id === o.id && view.payment_status === "SUCCEEDED"
                ? { order_id: view.id, payment_status: view.payment_status }
                : null;
            },
          },
        );
        verify(
          receipt.payment_status === "SUCCEEDED" && receipt.order_id === o.id,
          "Test payment was not confirmed.",
        );
      }),
    );
    if (this.mode === "delivery")
      this.step(
        2,
        "Payment verified",
        "The restaurant can now accept the paid order and mark it ready.",
      );
    await Promise.all(
      this.orders.map((o) => this.status(o, this.shop, "ACCEPTED")),
    );
    await Promise.all(starts.map((p, i) => this.ping(i, p)));
    if (this.mode === "delivery") await this.wait(1450);
    const released = await Promise.all(
      this.orders.map((o) => this.status(o, this.shop, "READY")),
    );
    verify(
      released.every(
        (o) => o.status === "READY" && o.payment_status === "SUCCEEDED",
      ),
      "The kitchen did not confirm every order.",
    );
    this.log(
      "QUEUE",
      `${released.length} paid and ready · waiting for worker offers`,
    );
  }
  async offers(index, count = 1, seconds = 22) {
    const rider = this.riders[index];
    return this.until(
      async () => {
        const { offers } = await this.request(
          `riders/${rider.id}/offers?details=true`,
          rider,
        );
        verify(
          offers.length <= rider.capacity,
          "More offers arrived than this rider can hold.",
        );
        return offers.length >= count && offers;
      },
      seconds,
      "No eligible offer arrived in time. Check the worker and try a fresh fleet.",
      900,
    );
  }
  async claim(index, offer, late = false) {
    const rider = this.riders[index];
    const view = await this.request(
      `riders/${rider.id}/offers/${offer.offer_id}/accept`,
      rider,
      {},
      { late },
    );
    if (late) return view;
    const order = this.orders.find((o) => o.id === offer.order_id);
    verify(
      order &&
        order.rider === undefined &&
        view.id === order.id &&
        view.rider_id === rider.id &&
        view.dispatch_status === "ASSIGNED",
      "Rider assignment could not be verified.",
    );
    order.rider = index;
    const load = this.orders.filter((o) => o.rider === index && !o.done).length;
    verify(load <= rider.capacity, "Rider capacity exceeded.");
    this.peak = Math.max(this.peak, load);
    this.emit("stats");
    this.log(
      "CLAIM",
      `${order.label} → Rider ${index + 1}`,
      `${load}/${rider.capacity} slots`,
    );
    return order;
  }
  async inspect(order) {
    const evidence = await this.request(
      `orders/${order.id}/dispatch`,
      this.riders[order.rider],
    );
    const zone = evidence.zone;
    this.log(
      "MATCH",
      `${order.label} · ${evidence.decision} · ${evidence.distance_m} m away`,
      `${evidence.phases_seconds.assignment}s to assign`,
    );
    if (zone)
      this.log(
        "ZONE",
        `${zone.radius_m} m radius · ${zone.waiting} waiting · ${zone.free_slots} free slots`,
        zone.level,
      );
    return evidence;
  }

  async move(order, target, steps = 1, pace = 1600) {
    this.focus = order.index;
    this.emit("stats");
    const initial = this.positions[order.rider];
    const estimates = [];
    for (let n = 1; n <= steps; n++) {
      await this.wait(pace);
      const point = {
        lat: initial.lat + ((target.lat - initial.lat) * n) / steps,
        lng: initial.lng + ((target.lng - initial.lng) * n) / steps,
      };
      const seen = await this.ping(order.rider, point);
      const view = await this.until(
        () =>
          order.connected &&
          order.live?.rider_location?.online &&
          Date.parse(order.live.rider_location.last_seen) >= Date.parse(seen) &&
          order.live,
        16,
        "Tracking did not confirm the new GPS fix. ETA is unavailable.",
      );
      verify(Number.isFinite(view.eta_seconds), "Tracking has no current ETA.");
      estimates.push(view.eta_seconds);
    }
    return estimates;
  }
  async collect(order) {
    const view = await this.status(
      order,
      this.riders[order.rider],
      "PICKED_UP",
    );
    verify(view.status === "PICKED_UP", "Pickup was not confirmed.");
    this.log("RIDER", order.label + " · picked up");
  }
  async deliver(order, steps = 1, pace = 1600) {
    const estimates = await this.move(order, order.delivery, steps, pace);
    const view = await this.status(
      order,
      this.riders[order.rider],
      "DELIVERED",
    );
    verify(view.status === "DELIVERED", "Delivery was not confirmed.");
    await this.until(
      () => order.live?.status === "DELIVERED",
      14,
      "The stream did not confirm delivery.",
    );
    order.done = true;
    this.completed++;
    const next = this.orders.find((o) => !o.done && o.rider !== undefined);
    if (next) this.focus = next.index;
    this.emit("stats");
    return estimates;
  }
  async single() {
    const late = this.mode === "expiry";
    this.step(
      late ? 1 : 3,
      "Finding a rider",
      "The queue worker is looking for the nearest rider with a free slot.",
    );
    const [first] = await this.offers(0);
    let order;
    if (late) {
      this.expiry = Date.parse(first.expires_at);
      this.step(
        2,
        "Let the offer expire",
        `Rider 1 is ${first.distance_m} m away. We’ll leave this offer unanswered until the worker offers it to Rider 2.`,
      );
      this.log(
        "OFFER",
        "Rider 1 · intentionally unanswered",
        `${first.distance_m} m`,
      );
      // Avoid polling during the offer window. Local time is a pacing hint
      // only. The worker and database still decide when the offer expires.
      await this.wait(
        Math.max(0, Math.min(28000, this.expiry - Date.now() - 2500)),
      );
      const [second] = await this.offers(1, 1, 55);
      this.expiry = null;
      verify(
        first.order_id === second.order_id &&
          first.offer_id !== second.offer_id,
        "The replacement offer did not match.",
      );
      this.step(
        3,
        "Replacement offered",
        "Testing the original rider’s expired offer against the same order.",
      );
      const code = await this.claim(0, first, true);
      this.proof(
        `Rider 1’s late acceptance returned HTTP ${code} · OFFER_EXPIRED.`,
      );
      this.step(
        4,
        "Late claim rejected",
        "Only the current offer can claim this order.",
      );
      order = await this.claim(1, second);
      const history = (await this.read(order)).timeline;
      const expired = history.find((e) => e.event === "OFFER_EXPIRED");
      const sent = history.filter((e) => e.event === "OFFER_SENT");
      verify(
        expired &&
          Date.parse(expired.at) >= Date.parse(first.expires_at) &&
          sent.length === 2 &&
          expired.id > sent[0].id &&
          expired.id < sent[1].id,
        "The server timeline did not confirm reassignment.",
      );
      this.proof(
        `Offer expired after ${((Date.parse(expired.at) - Date.parse(sent[0].at)) / 1000).toFixed(2)} s. Rider 2 accepted from ${second.distance_m} m away.`,
      );
    } else {
      order = await this.claim(0, first);
    }
    const evidence = await this.inspect(order);
    this.step(
      late ? 5 : 4,
      late ? "Rider 2 took over" : "Rider assigned",
      `${evidence.distance_m} m to pickup at dispatch. Watch the marker move when the tracking stream reports a fix.`,
    );
    await this.move(order, this.layout.near, late ? 1 : 2);
    await this.collect(order);
    if (late) {
      await this.deliver(order, 2);
      return;
    }
    this.step(
      5,
      "On the way",
      "Asking support “Where is my order?” using the customer’s live order.",
    );
    await this.wait(900);
    const reply = await this.request("support/ask", order.customer, {
      order_id: order.id,
      question: "Where is my order?",
    });
    verify(
      reply.order_id === order.id &&
        reply.status === "PICKED_UP" &&
        reply.tools_used?.length,
      "Support could not verify the current trip.",
    );
    this.log("TOOLS", reply.tools_used.join(" · "), reply.router);
    this.emit(
      "support",
      reply.answer.replace(
        /-?\d+\.\d{5}, -?\d+\.\d{5}/g,
        "the simulated position",
      ),
    );
    this.step(
      6,
      "Following the rider",
      "The customer’s ETA comes from the live stream. This trip uses accelerated simulated movement.",
    );
    const estimates = await this.deliver(order, 4, 4100);
    this.proof(
      `${evidence.phases_seconds.assignment} s from READY to assignment. ${reply.tools_used.length} support tools used.`,
    );
    this.proof(
      `${estimates.length} drop-off fixes confirmed by SSE. ETA moved from ${estimates[0]} s to ${estimates.at(-1)} s before delivery.`,
    );
  }
  async race() {
    const limit = this.riders[0].capacity;
    this.step(
      1,
      "Competing for slots",
      `${this.orders.length} simultaneous READY requests. The rider has ${limit} slots.`,
    );
    const offers = await this.offers(0, limit);
    verify(
      new Set(offers.map((o) => o.order_id)).size === limit,
      "Reservations did not cover distinct orders.",
    );
    const winners = await Promise.all(offers.map((o) => this.claim(0, o)));
    this.step(
      2,
      "Capacity reached",
      "Checking assignment counts and the waiting order directly against the API.",
    );
    const views = await Promise.all(this.orders.map((o) => this.read(o)));
    const waiting = views.filter(
      (o) => o.dispatch_status === "SEARCHING" && !o.rider_id,
    );
    const occupied = views.filter(
      (o) =>
        o.rider_id === this.riders[0].id && o.dispatch_status === "ASSIGNED",
    );
    verify(
      occupied.length === limit &&
        waiting.length === 1 &&
        !occupied.some((o) => o.batch),
      "Could not confirm independent slots and a waiting order.",
    );
    const queued = this.orders.find((o) => o.id === waiting[0].id);
    await Promise.all(winners.map((winner) => this.inspect(winner)));
    this.proof(
      `${occupied.length}/${limit} slots occupied by independent orders. ${queued.label} remained SEARCHING.`,
    );
    this.step(
      3,
      "One order waits",
      `${queued.label} must wait until a slot is released. Collecting the first two orders.`,
    );
    await this.move(winners[0], this.layout.near);
    for (const o of winners) await this.collect(o);
    await this.deliver(winners[0], 2);
    this.step(
      4,
      "Slot released",
      "Watching for a new offer for the waiting order.",
    );
    const [next] = await this.offers(0);
    verify(
      next.order_id === queued.id,
      "The freed slot did not go to the waiting order.",
    );
    await this.claim(0, next);
    await this.inspect(queued);
    const assignment = (await this.read(queued)).timeline.find(
      (e) => e.event === "RIDER_ASSIGNED",
    );
    const release = winners[0].live.timeline.find(
      (e) => e.event === "DELIVERED",
    );
    verify(
      assignment.id > release.id,
      "The assignment did not follow release.",
    );
    this.proof(
      `${queued.label} assigned ${((Date.parse(assignment.at) - Date.parse(release.at)) / 1000).toFixed(2)} s after release.`,
    );
    this.step(
      5,
      "Waiting order assigned",
      "Finish the second drop, return to the kitchen and deliver the remaining order.",
    );
    await this.deliver(winners[1]);
    await this.move(queued, this.layout.near);
    await this.collect(queued);
    await this.deliver(queued);
  }
  async batch() {
    this.step(
      1,
      "Looking for a pair",
      "One restaurant, two nearby drops. A proposal alone does not confirm a batch.",
    );
    const offers = await this.offers(0, this.orders.length);
    for (const offer of offers) await this.claim(0, offer);
    this.step(
      2,
      "Checking the route",
      "The second acceptance rechecks both customers’ delivery times.",
    );
    const views = await Promise.all(this.orders.map((o) => this.read(o)));
    const details = await Promise.all(this.orders.map((o) => this.inspect(o)));
    const route = details[0].route;
    verify(
      views.every((o) => o.batch) &&
        new Set(views.map((o) => o.stop_number)).size === 2 &&
        details.every(
          (d) => d.decision === "COMPATIBLE_BATCH" && d.route?.at_confirmation,
        ),
      "The worker did not confirm a timed batch. Check the decision in Engineering View.",
    );
    const [first, second] = [1, 2].map(
      (n) => this.orders[views.findIndex((o) => o.stop_number === n)],
    );
    const saving = route.separate_m - route.combined_m;
    verify(
      saving > 0 && route.saving_pct > 0,
      "The route did not reduce distance.",
    );
    this.proof(
      `${route.separate_m} m separate → ${route.combined_m} m shared. Estimated saving ${saving.toFixed(1)} m (${route.saving_pct}%).`,
    );
    for (const order of [first, second]) {
      const t = details[order.index].route.at_confirmation;
      verify(
        Math.min(t.freshness_slack_seconds, t.promise_slack_seconds) >=
          t.required_slack_seconds,
        "A delivery time margin fell below its minimum.",
      );
      this.proof(
        `${order.label} · ${t.freshness_slack_seconds} s freshness margin and ${t.promise_slack_seconds} s promise margin at confirmation. Minimum ${t.required_slack_seconds} s.`,
      );
    }
    this.emit("route", [first, second]);
    this.step(
      3,
      `${route.saving_pct}% shorter`,
      `Confirmed drop order · ${first.label} then ${second.label}. The distance model excludes the approach to the kitchen.`,
    );
    await this.move(first, this.layout.near);
    await this.collect(first);
    await this.collect(second);
    this.step(
      4,
      "Both orders collected",
      "Both pickups are recorded. The rider follows the confirmed stop order.",
    );
    await this.deliver(first, 2);
    this.step(
      5,
      "First stop complete",
      `Only ${second.label} remains. Its ETA now excludes the completed stop.`,
    );
    await this.deliver(second, 2);
  }
  async play() {
    this.step(
      0,
      "Opening a test fleet",
      "Creating temporary actors and placing orders through the live API.",
    );
    try {
      await this.prepare();
      if (this.mode === "capacity") await this.race();
      else if (this.mode === "batch") await this.batch();
      else await this.single();
      const views = await Promise.all(this.orders.map((o) => this.read(o)));
      verify(
        views.every(
          (o, i) =>
            o.id === this.orders[i].id &&
            o.rider_id === this.riders[this.orders[i].rider].id &&
            this.orders[i].live.status === o.status &&
            o.status === "DELIVERED" &&
            o.payment_status === "SUCCEEDED" &&
            o.timeline.filter((e) => e.event === "RIDER_ASSIGNED").length ===
              1 &&
            o.timeline.filter((e) => e.event === "DELIVERED").length === 1,
        ),
        "Final order history did not pass verification.",
      );
      this.proof(
        `${views.length} paid and delivered. One assignment event per order. Peak observed rider load ${this.peak}/${this.riders[0].capacity}.`,
      );
      this.step(
        scenarios[this.mode].steps.length,
        "Delivery verified",
        "The final API reads agree with the tracking streams. Inspect the evidence below or try another scenario.",
      );
    } finally {
      this.stop();
      if (this.trackingError) throw this.trackingError;
    }
  }
}
