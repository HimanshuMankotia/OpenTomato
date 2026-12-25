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
    });
    form.insertBefore(locate, form.querySelector('[type="submit"]'));
  }

  async function say(order, text) {
    const reply = await api("support/ask", {
      order_id: order.id,
      question: text,
    });
    notice.textContent = reply.answer;
  }

  async function refresh() {
    const list = $("deliveries");
    const sections = [];
    if (role === "rider") {
      const data = await api("riders/" + user.id + "/offers");
      for (const offer of data.offers) {
        const item = document.createElement("section");
        item.textContent = "New offer " + offer.order_id.slice(0, 8);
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
    const { orders } = await api("orders");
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
      item.append(title);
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
          button("Track live", () => tracking.open(order.id)),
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
    const shops = async () => {
      const { restaurants } = await account.api("account/restaurants");
      form.restaurant.replaceChildren(
        ...restaurants.map(
          (shop, i) => new Option("Kitchen " + (i + 1), shop.id),
        ),
      );
      form.querySelector('[type="submit"]').disabled = !restaurants.length;
      if (!restaurants.length)
        notice.textContent = "A restaurant must set its pickup point first.";
    };
    $("actions").append(button("Refresh restaurants", shops));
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
  $("actions").append(form);
  if (role === "rider") {
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    const gps = roleLive.riderGPS(api, user.id, status);
    const toggle = button("Share live GPS", () => {
      toggle.textContent = gps.toggle() ? "Stop live GPS" : "Share live GPS";
    });
    $("actions").append(toggle, status);
  }
  $("signout").onclick = action(account.signOut);
  $("refresh").onclick = action(refresh);
  await action(refresh)();
})();
