(async () => {
  const user = await account.ready;
  if (user?.role !== "admin") return;
  const refresh = document.getElementById("reload");
  const summary = document.getElementById("delay-summary");
  const table = document.getElementById("delay-orders");
  async function load() {
    refresh.disabled = true;
    try {
      const { orders } = await account.api("ops/delays");
      table.replaceChildren(
        ...orders.map((order) => {
          const row = document.createElement("tr");
          for (const value of [
            order.id,
            order.status,
            order.delay_reason,
            order.surge ? "Yes" : "No",
          ]) {
            const cell = document.createElement("td");
            cell.textContent = value.replaceAll("_", " ");
            row.append(cell);
          }
          return row;
        }),
      );
      summary.textContent = orders.length
        ? orders.length + " open orders"
        : "No open orders.";
    } catch (error) {
      table.replaceChildren();
      summary.textContent = error.message;
    } finally {
      refresh.disabled = false;
    }
  }
  refresh.onclick = load;
  const $ = (id) => document.getElementById(id);
  const { el, money } = market;
  let page = 0,
    selected,
    version = 0,
    map,
    layer;
  function inspect(order, focus) {
    selected = order.id;
    const view = $("event-view");
    const points = [
      [order.pickup_lat, order.pickup_lng, "Pickup"],
      [order.lat, order.lng, "Drop-off"],
    ];
    if (order.rider_lat != null)
      points.push([
        order.rider_lat,
        order.rider_lng,
        order.online ? "Rider" : "Last rider fix",
      ]);
    $("ops-map").hidden = false;
    if (!map) {
      map = market.mapAt($("ops-map"));
      layer = L.layerGroup().addTo(map);
    }
    layer.clearLayers();
    points.forEach(([lat, lng, title], i) =>
      L.circleMarker([lat, lng], {
        color: ["#d93820", "#157557", "#3442bf"][i],
        radius: 8,
        fillOpacity: 0.85,
      })
        .bindTooltip(title, { permanent: true })
        .addTo(layer),
    );
    if (focus)
      map.fitBounds(
        points.map((p) => p.slice(0, 2)),
        { padding: [34, 34], maxZoom: 15 },
      );
    view.replaceChildren(
      el("h3", order.name || "Kitchen " + order.restaurant_id.slice(0, 8)),
      el("p", "#" + order.id),
      el("p", order.items.map((d) => d.quantity + " × " + d.name).join(", ")),
      el(
        "p",
        money(order.total) + " · " + (order.paid ? "Paid" : "Payment pending"),
      ),
    );
    if (order.rider_id || order.offered_to)
      view.append(
        el(
          "b",
          (order.rider_id ? "Assigned to " : "Offered to ") +
            (order.rider_id || order.offered_to).slice(0, 8),
        ),
      );
    if (order.quote)
      view.append(
        el(
          "p",
          money(order.quote.rupees) +
            " simulated payout · " +
            order.quote.km +
            " km",
        ),
      );
    if (order.seen)
      view.append(
        el(
          "p",
          (order.online ? "Online" : "Offline") +
            " · Last GPS " +
            new Date(order.seen).toLocaleTimeString(),
        ),
      );
    for (const e of order.timeline || [])
      view.append(
        el(
          "div",
          new Date(e.at).toLocaleTimeString() +
            "  ·  " +
            e.event.replaceAll("_", " "),
          "event-line",
        ),
      );
    for (const b of $("activity").children)
      b.setAttribute("aria-pressed", String(b.dataset.id === selected));
  }
  async function monitor() {
    const current = ++version;
    try {
      const data = await account.api(
        "market/monitor?page=" +
          page +
          "&all_fleets=" +
          ($("scope").value === "all"),
        undefined,
        { headers: { Authorization: await account.authorization() } },
      );
      if (current !== version) return;
      const total = Object.values(data.counts).reduce((a, n) => a + n, 0);
      $("counts").replaceChildren(
        ...Object.entries({ Total: total, ...data.counts }).map(
          ([state, n]) => {
            const cell = el("div", state.replaceAll("_", " "));
            cell.append(el("strong", n));
            return cell;
          },
        ),
      );
      $("page").textContent =
        "Page " + (page + 1) + " of " + Math.max(1, Math.ceil(total / 40));
      $("prev").disabled = !page;
      $("next-page").disabled = (page + 1) * 40 >= total;
      $("activity").replaceChildren(
        ...data.orders.map((o) => {
          const b = el("button", undefined, "activity-row");
          b.dataset.id = o.id;
          b.append(
            el(
              "small",
              "#" +
                o.id.slice(0, 8) +
                " · " +
                new Date(o.created_at).toLocaleString(),
            ),
            el("b", o.name || "Kitchen " + o.restaurant_id.slice(0, 8)),
            el(
              "p",
              o.status.replaceAll("_", " ") +
                " · " +
                money(o.total) +
                " · " +
                (o.paid ? "Paid" : "Unpaid") +
                (o.offered_to && !o.rider_id ? " · Offer pending" : ""),
            ),
          );
          b.onclick = () => {
            inspect(o, true);
            if (innerWidth < 850) $("ops-map").scrollIntoView();
          };
          return b;
        }),
      );
      const row = data.orders.find((o) => o.id === selected) || data.orders[0];
      if (row) inspect(row, row.id !== selected);
      else {
        $("ops-map").hidden = true;
        $("event-view").textContent = "No orders in this view.";
      }
      $("ops-message").textContent =
        "Updated " + new Date().toLocaleTimeString();
    } catch (e) {
      $("ops-message").textContent = e.message;
    }
  }
  $("prev").onclick = () => {
    page--;
    monitor();
  };
  $("next-page").onclick = () => {
    page++;
    monitor();
  };
  $("scope").onchange = () => {
    page = 0;
    monitor();
  };
  $("sync-ops").onclick = monitor;
  await Promise.all([monitor(), load()]);
  setInterval(() => {
    if (!document.hidden) monitor();
  }, 6000);
  setInterval(() => {
    if (!document.hidden) load();
  }, 30000);
})();
