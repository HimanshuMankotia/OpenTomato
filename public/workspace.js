(async () => {
  const user = await account.ready;
  if (!user) return;

  const $ = (id) => document.getElementById(id);
  const notice = $("workspace-status");
  const role = user.role;
  const names = {
    customer: "Customer",
    restaurant: "Restaurant",
    rider: "Rider",
  };
  $("title").textContent = names[role] + " workspace";
  const tracking =
    role === "customer"
      ? roleLive.customerTracking(
          $("customer-track"),
          $("tracking-status"),
          $("role-map"),
        )
      : null;
  $("stop-tracking").onclick = () => tracking?.stop();

  async function api(path, body, headers = {}) {
    return account.api(path, body, {
      headers: { Authorization: await account.authorization(), ...headers },
    });
  }

  function action(fn) {
    return async (event) => {
      event?.preventDefault();
      notice.textContent = "";
      const button =
        event?.submitter ||
        (event?.currentTarget instanceof HTMLButtonElement
          ? event.currentTarget
          : null);
      if (button) button.disabled = true;
      try {
        await fn();
      } catch (error) {
        notice.textContent = error.message;
      } finally {
        if (button) button.disabled = false;
      }
    };
  }

  function button(label, fn) {
    const control = document.createElement("button");
    control.className = "btn";
    control.type = "button";
    control.textContent = label;
    control.onclick = action(fn);
    return control;
  }

  function point(form) {
    return { lat: form.lat.valueAsNumber, lng: form.lng.valueAsNumber };
  }

  const fields =
    '<label>Latitude<input type="number" name="lat" min="-90" max="90" step="any" required></label><label>Longitude<input type="number" name="lng" min="-180" max="180" step="any" required></label>';
  const form = document.createElement("form");
  form.className = "account-form";
  function locationButton(form) {
    const locate = button("Use device location", async () => {
      const position = await new Promise((resolve, reject) =>
        navigator.geolocation.getCurrentPosition(resolve, reject, {
          timeout: 10000,
        }),
      );
      form.lat.value = position.coords.latitude;
      form.lng.value = position.coords.longitude;
      form.dispatchEvent(new Event("change"));
    });
    form.insertBefore(locate, form.querySelector('[type="submit"]'));
  }

  async function say(order, text) {
    const reply = await api("support/ask", {
      order_id: order.id,
      question: text,
    });
    notice.textContent = reply.answer;
    notice.scrollIntoView({ block: "center" });
  }

  const { el, money } = market;
  const actions = $("actions");
  const locate = async () => {
    const position = await new Promise((resolve, reject) =>
      navigator.geolocation.getCurrentPosition(resolve, reject, {
        timeout: 10000,
      }),
    );
    return [position.coords.latitude, position.coords.longitude];
  };
  const common = { actions, button, notice, api, refresh, form, locate };
  function navigation(order) {
    const pickup = order.status === "READY";
    const to = pickup
      ? [order.pickup_lat, order.pickup_lng]
      : [order.lat, order.lng];
    const link = el(
      "a",
      pickup ? "Navigate to pickup" : "Navigate to drop-off",
      "btn primary",
    );
    const url = new URL("https://www.google.com/maps/dir/");
    url.search = new URLSearchParams({
      api: 1,
      destination: to.join(","),
      travelmode: "driving",
      dir_action: "navigate",
    });
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }
  let sequence = 0,
    lastView,
    lastOffer;
  async function refresh() {
    const request = ++sequence;
    const data = await api("market/inbox");
    if (request !== sequence) return;
    $("sync").textContent = "Updated " + new Date().toLocaleTimeString();
    const signature = JSON.stringify([
      data.orders,
      data.offers.map((o) => o.offer_id),
    ]);
    if (lastView === signature) return;
    lastView = signature;
    const list = $("deliveries");
    const sections = [];
    if (role === "rider") {
      const alert = $("offer-alert");
      alert.hidden = !data.offers.length;
      alert.replaceChildren();
      for (const offer of data.offers) {
        const item = document.createElement("section");
        item.className = "offer";
        const remaining = el("strong");
        const deadline = performance.now() + Number(offer.seconds_left) * 1000;
        const place = offer.name || "Pickup";
        const prompt = el(
          "p",
          place + " · " + money(offer.quote.rupees) + " simulated payout",
        );
        const view = button("View offer", () =>
          item.scrollIntoView({ block: "center" }),
        );
        alert.append(prompt, view);
        if (
          lastOffer !== offer.offer_id &&
          navigator.userActivation?.hasBeenActive
        )
          navigator.vibrate?.(150);
        lastOffer = offer.offer_id;
        item.append(
          el("h3", "New offer " + offer.order_id.slice(0, 8)),
          el(
            "p",
            place +
              " · " +
              (offer.area || [offer.pickup_lat, offer.pickup_lng].join(", ")),
          ),
          el(
            "p",
            Math.round(offer.distance_m) +
              " m to pickup · " +
              offer.quote.km +
              " km total estimate",
          ),
          el(
            "b",
            money(offer.quote.rupees) +
              " simulated payout" +
              (offer.surge ? " · Surge included" : ""),
          ),
          remaining,
        );
        function tick() {
          const seconds = Math.max(
            0,
            Math.ceil((deadline - performance.now()) / 1000),
          );
          remaining.textContent = seconds
            ? "Accept within " + seconds + "s"
            : "Expired";
          if (!seconds) item.querySelector("button").disabled = true;
          else if (item.isConnected) setTimeout(tick, 500);
        }
        setTimeout(tick, 0);
        item.append(
          button("Accept offer", async () => {
            await api(
              "riders/" + user.id + "/offers/" + offer.offer_id + "/accept",
              {},
            );
            await refresh();
          }),
        );
        sections.push(item);
      }
    }
    const { orders } = data;
    for (const order of orders) {
      const item = document.createElement("section");
      const title = document.createElement("p");
      title.textContent =
        "#" +
        order.id.slice(0, 8) +
        " · " +
        order.status +
        " · ₹" +
        order.total;
      item.className = "receipt";
      item.append(title);
      if (order.name) item.append(el("h3", order.name));
      if (order.items.length)
        item.append(
          el(
            "p",
            order.items.map((d) => d.quantity + " × " + d.name).join(" · "),
          ),
        );
      item.append(
        el(
          "small",
          new Date(order.created_at).toLocaleString() +
            " · " +
            (order.paid ? "Paid" : "Payment pending"),
        ),
      );
      if (role === "rider" && order.quote) {
        item.append(
          el(
            "p",
            money(order.quote.rupees) +
              " simulated payout · " +
              order.quote.km +
              " km",
          ),
        );
        if (["READY", "PICKED_UP"].includes(order.status))
          item.append(navigation(order));
      }
      const id = "orders/" + order.id;
      const set = (name, status) =>
        item.append(
          button(name, async () => {
            await api(id + "/status", { status });
            await refresh();
          }),
        );
      if (role === "customer") {
        if (!order.paid && order.status === "PLACED")
          item.append(
            button("Confirm test payment", async () => {
              await api("payments/eval/" + order.id, {});
              await refresh();
            }),
          );
        if (order.status === "PLACED") set("Cancel", "CANCELLED");
        item.append(
          button("Track live", () => {
            tracking.open(order.id);
            $("customer-track").scrollIntoView({ block: "start" });
          }),
          button("Ask about this order", async () => {
            const question = window.prompt(
              "Ask about your delivery",
              "Where is my order?",
            );
            if (question?.trim()) await say(order, question.trim());
          }),
        );
      } else if (role === "restaurant") {
        if (order.status === "PLACED" && order.paid)
          set("Accept order", "ACCEPTED");
        if (order.status === "ACCEPTED") {
          set("Mark ready", "READY");
          set("Cancel", "CANCELLED");
        }
      } else {
        if (order.status === "READY") set("Confirm pickup", "PICKED_UP");
        if (order.status === "PICKED_UP") set("Confirm delivery", "DELIVERED");
      }
      sections.push(item);
    }
    if (sections.length) list.replaceChildren(...sections);
    else list.textContent = "No deliveries yet.";
  }

  if (role === "customer") {
    form.innerHTML =
      '<label>Restaurant<select name="restaurant" required></select></label><label>Order total (₹)<input name="total" type="number" required min="0.01" step="0.01"></label>' +
      fields +
      '<button class="btn primary" type="submit">Place order</button>';
    form.querySelector('[name="lat"]').closest("label").firstChild.textContent =
      "Drop-off latitude";
    form.querySelector('[name="lng"]').closest("label").firstChild.textContent =
      "Drop-off longitude";
    let pending;
    const legacy = el("details", undefined, "editor");
    legacy.append(el("summary", "Custom test order"));
    actions.append(legacy);
    const shops = async () => {
      const { restaurants } = await account.api("account/restaurants");
      form.restaurant.replaceChildren(
        ...restaurants
          .filter((shop) => !shop.market)
          .map((shop, i) => new Option("Kitchen " + (i + 1), shop.id)),
      );
      form.querySelector('[type="submit"]').disabled =
        !form.restaurant.options.length;
      legacy.hidden = !form.restaurant.options.length;
      if (!restaurants.length)
        notice.textContent = "A restaurant must set its pickup point first.";
    };
    legacy.append(button("Refresh restaurants", shops), form);
    await action(() => market.browse(common))();
    if (!actions.querySelector(".market")) legacy.open = true;
    await action(shops)();
    form.onsubmit = action(async () => {
      const body = {
        restaurant_id: form.restaurant.value,
        total: form.total.valueAsNumber,
        delivery: point(form),
      };
      const fingerprint = JSON.stringify(body);
      if (pending?.fingerprint !== fingerprint)
        pending = { fingerprint, key: crypto.randomUUID() };
      await api("orders", body, { "Idempotency-Key": pending.key });
      pending = null;
      await refresh();
    });
  } else {
    form.innerHTML =
      fields +
      '<button class="btn primary" type="submit">' +
      (role === "restaurant" ? "Save pickup point" : "Send rider position") +
      "</button>";
    form.onsubmit = action(async () => {
      if (role === "restaurant")
        await account.api("account/pickup", point(form));
      else await api("riders/" + user.id + "/location", point(form));
      await refresh();
      notice.textContent = "Position saved.";
    });
  }
  locationButton(form);
  if (role === "restaurant") {
    $("inbox-title").textContent = "Kitchen orders";
    await action(() => market.kitchen(common))();
    if (!form.isConnected) actions.append(form);
  }
  if (role === "rider") {
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    const gps = roleLive.riderGPS(api, user.id, status, () => {
      toggle.textContent = "Share live GPS";
    });
    const toggle = button("Share live GPS", () => {
      toggle.textContent = gps.toggle() ? "Stop live GPS" : "Share live GPS";
    });
    const manual = el("details", undefined, "editor");
    manual.append(el("summary", "Send a single position"), form);
    const controls = el("div", undefined, "rider-controls");
    toggle.classList.add("primary");
    controls.append(
      el("h2", "Ready to ride?"),
      el(
        "p",
        "Share your location to receive nearby offers. Keep this tab open.",
      ),
      toggle,
      status,
    );
    actions.append(controls, manual);
    $("inbox-title").textContent = "Offers & deliveries";
  }
  $("signout").onclick = action(account.signOut);
  $("refresh").onclick = action(refresh);
  await action(refresh)();
  async function poll() {
    if (!document.hidden) {
      try {
        await refresh();
      } catch (e) {
        $("sync").textContent = e.message;
      }
    }
    setTimeout(poll, role === "rider" ? 2500 : 6000);
  }
  setTimeout(poll, 2500);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) action(refresh)();
  });
})();
