const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const view = $("#view"),
  dialog = $("#dialog");
const icon = (name) => `<i data-lucide="${name}"></i>`;
const esc = (x) =>
  String(x).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const short = (id) => "#" + id.slice(0, 8).toUpperCase();
const addr = (p) =>
  p ? `${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}` : "Select a point";
const point = (p) => [p.lat, p.lng],
  clock = (s) =>
    new Date(s).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
const label = (s) =>
  s
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (c) => c.toUpperCase());
const closed = (o) => ["DELIVERED", "CANCELLED"].includes(o?.status);
let toastTimer,
  page,
  controller,
  clean = [],
  map,
  markers = [],
  gpsTimer,
  sharing,
  latest,
  gpsInfo,
  active,
  rev = 0;
const key = "opentomato.v1";
let data = JSON.parse(localStorage.getItem(key) || '{"sessions":[]}');
if (location.hash.startsWith("#join/")) {
  try {
    let link = JSON.parse(atob(decodeURIComponent(location.hash.substring(6))));
    if (
      !/^[\da-f-]{36}$/.test(link.id) ||
      !/^[\da-f-]{36}$/.test(link.rider.id) ||
      typeof link.rider.token !== "string"
    )
      throw Error();
    data.sessions = data.sessions.filter((x) => x.id !== link.id);
    data.sessions.unshift({
      id: link.id,
      rider: link.rider,
      exp: Number(link.exp),
      pickup: link.pickup,
      delivery: link.delivery,
    });
    data.selected = link.id;
    localStorage.setItem(key, JSON.stringify(data));
  } catch {
    alert("This rider link is invalid.");
  }
  history.replaceState(null, "", "#rider");
}
data.sessions = data.sessions.filter((s) => s.exp > Date.now());
function save() {
  localStorage.setItem(key, JSON.stringify(data));
}
function toast(message) {
  const el = $("#toast");
  el.hidden = false;
  el.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4500);
}
async function api(path, actor, body, headers = {}, signal) {
  const res = await fetch("/api/" + path, {
    signal,
    method: body ? "POST" : "GET",
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(actor ? { Authorization: `Bearer ${actor.token}` } : {}),
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const out = await res.json().catch(() => null);
  if (!res.ok || !out) {
    const error = Error(
      out?.error?.message || `Service unavailable (${res.status})`,
    );
    error.status = res.status;
    error.retryMs = Number(res.headers.get("Retry-After")) * 1000 || 0;
    throw error;
  }
  return out;
}
async function health() {
  let el = $("#health");
  try {
    if (!(await api("health")).ok) throw Error();
    el.className = "health online";
    el.textContent = "System online";
  } catch {
    el.className = "health offline";
    el.textContent = "API offline";
  }
}
function on(sel, fn) {
  let e = $(sel);
  if (e)
    e.onclick = async (ev) => {
      ev.preventDefault();
      if (e.disabled) return;
      e.disabled = true;
      try {
        await fn(ev);
      } catch (err) {
        toast(err.message);
      } finally {
        e.disabled = false;
        draw();
      }
    };
}
function button(id, text, symbol, primary = false) {
  return `<button class="btn ${primary ? "primary" : ""}" id="${id}">${symbol ? icon(symbol) : ""}${text}</button>`;
}
const newLink = `<a class="btn primary" href="#new">${icon("plus")}New delivery</a>`;
function render(html) {
  view.innerHTML = html;
  draw();
}
function heading(title, description, action = "") {
  return `<section class="stackhead"><div><h2>${title}</h2><p>${description}</p></div>${action}</section>`;
}
function showMap(p, zoom = 15) {
  map = L.map("map", {
    worldCopyJump: true,
    zoomControl: false,
    zoomAnimation: false,
    fadeAnimation: false,
  });
  L.control.zoom({ position: "topright" }).addTo(map);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution:
      '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
  }).addTo(map);
  if (p) map.setView(point(p), zoom);
  else map.fitWorld();
}
function pins(pickup, drop, rider, fit = false) {
  if (!map) return;
  markers.forEach((m) => m.remove());
  markers = [];
  let points = [];
  for (const [p, css, symbol, title] of [
    [pickup, "shop", "store", "Restaurant"],
    [drop, "door", "map-pin", "Drop-off"],
    [
      rider,
      "driver",
      "bike",
      rider?.online === false ? "Last known position" : "Rider",
    ],
  ]) {
    if (!p) continue;
    const marker = L.marker(point(p), {
      icon: L.divIcon({
        className: "pin " + css,
        iconSize: [38, 38],
        iconAnchor: [19, 37],
        html: icon(symbol),
      }),
      title,
    })
      .addTo(map)
      .bindTooltip(title);
    markers.push(marker);
    points.push(point(p));
  }
  if (fit && points.length)
    map.fitBounds(points, { padding: [52, 52], maxZoom: 16, animate: false });
  draw();
}
function locate() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation)
      return reject(
        Error("GPS is unavailable. Select your location on the map."),
      );
    navigator.geolocation.getCurrentPosition(
      (pos) =>
        resolve({
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          captured_at: new Date(pos.timestamp).toISOString(),
          accuracy: Math.round(pos.coords.accuracy),
        }),
      (reason) => {
        const error = Error(
          "GPS unavailable. Allow location access or choose a point on the map.",
        );
        error.retryFix = reason.code === 2 || reason.code === 3;
        reject(error);
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 12000 },
    );
  });
}
function createForm() {
  const existing = active?.customer ? active : null;
  render(
    heading(
      "New delivery",
      "Set both locations on the map or use your device GPS.",
      `<a class="textlink" href="#orders">${icon("arrow-left")} Orders</a>`,
    ) +
      `
 <div class="workspace"><div class="panel flow">
 <div><h3>Where to?</h3><p class="sm">Choose a stop, then tap the map to place its pin.</p></div>
 <div class="stops">
 <button id="pickup" class="stop">${icon("store")}<span>Restaurant<small></small></span></button>
 <button id="drop" class="stop">${icon("map-pin")}<span>Drop-off<small></small></span></button></div>
 ${button("locate", "Use my location", "locate-fixed")}
 <details><summary>Enter coordinates instead</summary>
 <form id="coords" class="row"><input aria-label="Latitude" type="number" required step="any" min="-90" max="90" placeholder="Latitude"><input aria-label="Longitude" type="number" required step="any" min="-180" max="180" placeholder="Longitude"><button class="btn">Set</button></form></details>
 <label>Order total (₹)<input id="total" type="number" min=".01" step=".01" max="99999999" placeholder="Enter amount" inputmode="decimal"></label>
 <p class="sm">Test payments only. No money is charged. This browser keeps your session for six hours.</p>
 ${button("place", "Place order", "shopping-bag", true)}</div>
 <div class="mapbox"><div id="map"></div><span id="mapnote"></span></div></div>`,
  );
  let pick = existing?.pickup,
    drop,
    mode = pick ? "drop" : "pickup";
  showMap(pick || latest);
  if (!pick && !latest)
    api("area")
      .then((p) => {
        if (p.lat != null && page === "new" && !pick && !drop && map)
          map.setView(point(p), 11);
      })
      .catch(() => {});
  function update() {
    $("#pickup small").textContent = addr(pick);
    $("#drop small").textContent = addr(drop);
    for (let id of ["pickup", "drop"])
      $("#" + id).classList.toggle("chosen", mode === id);
    $("#mapnote").textContent =
      mode === "pickup"
        ? "Tap to set the restaurant"
        : "Tap to set the drop-off";
    pins(pick, drop);
  }
  function set(p, center = false) {
    if (!map || page !== "new") return;
    if (mode === "pickup") {
      pick = p;
      mode = "drop";
    } else drop = p;
    if (center) map.setView(point(p), 16);
    update();
  }
  map.on("click", (e) => set({ lat: e.latlng.lat, lng: e.latlng.wrap().lng }));
  for (const id of ["pickup", "drop"])
    on("#" + id, () => {
      mode = id;
      update();
    });
  $("#coords").onsubmit = (e) => {
    e.preventDefault();
    let [y, x] = e.target.elements;
    set({ lat: +y.value, lng: +x.value }, true);
    e.target.reset();
  };
  on("#locate", async () => {
    let b = $("#locate");
    b.textContent = "Getting GPS…";
    try {
      let { lat, lng } = await locate();
      set({ lat, lng }, true);
    } finally {
      b.innerHTML = icon("locate-fixed") + "Use my location";
    }
  });
  update();
  let reuse, requestKey, prev;
  on("#place", async () => {
    if (!pick || !drop)
      return toast("Choose the restaurant and drop-off first.");
    const amount = $("#total");
    amount.required = true;
    if (!amount.reportValidity()) return;
    let total = Number(amount.value);
    const payload = JSON.stringify([pick, drop, total]);
    if (prev !== payload) {
      requestKey = crypto.randomUUID();
      prev = payload;
      reuse = null;
    }
    if (!reuse) {
      if (pick === existing?.pickup) reuse = existing;
      else {
        let a = await api("eval/actors", null, {
          near: pick,
          riders: 1,
          restaurants: 1,
          customers: 1,
          rider_capacity: 2,
        });
        reuse = {
          customer: a.customers[0],
          restaurant: a.restaurants[0],
          rider: a.riders[0],
          exp: Date.now() + 21590000,
        };
      }
    }
    let o = await api(
      "orders",
      reuse.customer,
      { restaurant_id: reuse.restaurant.id, total, delivery: drop },
      { "Idempotency-Key": requestKey },
    );
    data.sessions.unshift({ ...reuse, id: o.id, pickup: pick, delivery: drop });
    data.selected = o.id;
    save();
    location.hash = "customer";
  });
}
function empty() {
  const titles = {
    customer: "Customer",
    orders: "Orders",
    restaurant: "Restaurant",
    rider: "Rider",
    map: "Live map",
    support: "Order support",
  };
  render(
    heading(titles[page], "Your delivery workspace") +
      `<section class="empty panel"><span class="art ${page === "rider" ? "mint" : page === "restaurant" ? "peach" : page === "map" ? "blue" : "butter"}"></span><h3>No deliveries yet</h3><p>Create an order to connect a customer, restaurant and rider. You can switch roles on the same delivery.</p>${newLink}</section>`,
  );
}
function selectOrder(id, role) {
  if (data.selected !== id) stopGPS();
  data.selected = id;
  save();
  if (page === role) route();
  else location.hash = role;
}
async function list() {
  const id = rev;
  render(
    heading(
      "Orders",
      "Deliveries created or joined in this browser.",
      newLink,
    ) + `<div class="panel" id="list">Loading orders…</div>`,
  );
  const rows = await Promise.all(
    data.sessions.map(async (s) => {
      try {
        return await api("orders/" + s.id, s.customer || s.rider);
      } catch {
        return null;
      }
    }),
  );
  if (rev !== id) return;
  $("#list").innerHTML = data.sessions
    .map((s, i) => {
      let o = rows[i];
      return `<button class="order" data-idx="${i}"><span>${icon("package")}${short(s.id)}</span><span>${o ? "₹" + o.total : "Rider link"}</span><span class="tag">${o ? label(o.status) : "Check offers"}</span>${icon("chevron-right")}</button>`;
    })
    .join("");
  $$(".order").forEach(
    (b) =>
      (b.onclick = () => {
        let s = data.sessions[b.dataset.idx];
        selectOrder(s.id, s.customer ? "customer" : "rider");
      }),
  );
  draw();
}
function stopGPS() {
  clearTimeout(gpsTimer);
  sharing?.abort();
  sharing = null;
  latest = null;
  gpsInfo = "";
  updateGPS();
}
function updateGPS() {
  if (!$("#gps")) return;
  $("#gps").innerHTML =
    icon("locate-fixed") + (sharing ? "Stop sharing" : "Share live GPS");
  $("#gpsnote").textContent =
    gpsInfo ||
    "Keep the rider view open to share GPS every 5 seconds. A rider goes offline after 60 seconds without a fix.";
}
async function shareGPS() {
  const s = active;
  if (sharing) return stopGPS();
  const session = new AbortController();
  sharing = session;
  async function poll() {
    if (sharing !== session) return;
    const started = performance.now();
    let retryMs = 0;
    try {
      const fix = await locate();
      if (sharing !== session) return;
      await sendFix(s, fix, session);
    } catch (e) {
      if (sharing !== session) return;
      if (
        e.status === 429 ||
        e.retryFix ||
        e instanceof TypeError ||
        e.name === "TimeoutError" ||
        e.status >= 500
      ) {
        retryMs = e.retryMs || 0;
        gpsInfo = "Location update interrupted. Retrying automatically…";
      } else {
        stopGPS();
        gpsInfo = e.message;
        toast(e.message);
      }
    } finally {
      updateGPS();
      if (sharing === session)
        gpsTimer = setTimeout(
          poll,
          Math.max(250, retryMs, 5000 - (performance.now() - started)),
        );
    }
  }
  gpsInfo = "Waiting for device location…";
  updateGPS();
  await poll();
}
async function sendFix(s, p, session = null) {
  let { accuracy, ...payload } = p;
  const signal =
    session && AbortSignal.any && AbortSignal.timeout
      ? AbortSignal.any([session.signal, AbortSignal.timeout(12000)])
      : session?.signal;
  const result = await api(
    `riders/${s.rider.id}/location`,
    s.rider,
    payload,
    {},
    signal,
  );
  if (sharing !== session || active !== s || page !== "rider") return;
  if (!result.updated) {
    if (!session) throw Error("The GPS fix was old. Please try again.");
    gpsInfo = "Waiting for a newer GPS fix…";
    return;
  }
  latest = p;
  gpsInfo = `${accuracy != null ? "GPS ±" + accuracy + " m" : "Map pin"} · ${addr(p)} · ${clock(result.last_seen)}`;
  if (page === "rider" && active.id === s.id) {
    pins(s.pickup, s.delivery, p, true);
    updateGPS();
  }
}
function pair() {
  const { rider, id, exp, pickup, delivery } = active;
  const link =
    location.origin +
    location.pathname +
    "#join/" +
    encodeURIComponent(
      btoa(JSON.stringify({ rider, id, exp, pickup, delivery })),
    );
  dialog.innerHTML = `<h3>Pair a rider phone</h3><p>Scan this private link on the rider’s device. It grants rider access to this fleet until ${clock(exp)}. Share it only with your rider.</p><canvas></canvas><div class="row">${button("copy", "Copy link", "copy", true)}${button("close", "Close")}</div>`;
  qr($("dialog canvas"), link, { width: 280, margin: 2 });
  dialog.showModal();
  on("#copy", async () => {
    await navigator.clipboard.writeText(link);
    toast("Private rider link copied");
  });
  on("#close", () => dialog.close());
}
const choices = {
  customer: "Customer",
  restaurant: "Restaurant",
  rider: "Rider",
  map: "Dispatch",
  support: "Support",
};
function workspace() {
  const s = active;
  const roles = s.customer ? Object.entries(choices) : [["rider", "Rider"]];
  const title = choices[page];
  render(
    heading(title, `Order ${short(s.id)}`, s.customer ? newLink : "") +
      `<div class="switcher">${roles.map(([id, name]) => `<a href="#${id}" ${page === id ? 'class="current"' : ""}>${name}</a>`).join("")}</div>
 <div class="workspace">
 <div class="flow">
 <div class="panel flow">
 <div id="state"><p>Connecting to order…</p></div>
 ${
   page === "rider"
     ? `<div class="flow" id="sharing">${button("gps", "Share live GPS", "locate-fixed", true)}
 <p class="sm" id="gpsnote"></p>
 ${button("pin", "Send one map position", "map-pin")}
 ${s.customer ? button("pair", "Pair a rider phone", "qr-code") : ""}
 <div id="offers"></div></div>`
     : ""
 }
 <div id="next" class="flow"></div>
 ${
   page === "support"
     ? `<form class="flow" id="ask"><label>Ask about this delivery<input required maxlength="400" placeholder="Where is my order?" id="q"></label>
 <div class="row"><button type="button" class="tag">Where is my order?</button><button type="button" class="tag">Why is it late?</button></div>
 ${button("submit", "Ask support", "send", true)}<div id="answer" aria-live="polite"></div></form>`
     : ""
 }
 </div>
 ${page === "map" || page === "rider" ? '<section class="panel details" id="decision" aria-live="polite" hidden></section>' : ""}
 <section class="panel details" id="history"><h3>Order activity</h3><p>Waiting for events…</p></section></div>
 <div class="mapbox"><div id="map"></div><span id="mapnote" role="status">Restaurant & drop-off</span></div></div>`,
  );
  showMap(s.pickup);
  pins(s.pickup, s.delivery, latest, true);
  if (page === "rider") {
    updateGPS();
    on("#gps", shareGPS);
    on("#pair", pair);
    let picking = false;
    on("#pin", () => {
      picking = !picking;
      $("#pin").textContent = picking
        ? "Cancel pin placement"
        : "Send one map position";
      $("#mapnote").textContent = picking
        ? "Tap your actual position on the map"
        : "Restaurant & drop-off";
      if (picking)
        $("#map").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    map.on("click", async (e) => {
      if (!picking) return;
      picking = false;
      stopGPS();
      $("#pin").textContent = "Send one map position";
      try {
        await sendFix(s, { lat: e.latlng.lat, lng: e.latlng.wrap().lng });
        $("#mapnote").textContent = "Position sent once";
        toast("Rider position sent");
      } catch (e) {
        toast(e.message);
      }
    });
    const id = rev;
    let timer;
    async function refresh() {
      try {
        const { offers } = await api(
          "riders/" + s.rider.id + "/offers?details=true",
          s.rider,
        );
        if (rev !== id) return;
        const offer = offers.find((o) => o.order_id === s.id);
        let box = $("#offers");
        if (offer) {
          box.innerHTML = `<div class="offer flow"><strong>Offer · ${offer.distance_m} m from pickup</strong><p>Accept before ${clock(offer.expires_at)}</p>${button("take", "Accept offer", "check", true)}</div>`;
          on("#take", async () => {
            let order = await api(
              `riders/${s.rider.id}/offers/${offer.offer_id}/accept`,
              s.rider,
              {},
            );
            if (id === rev) {
              box.innerHTML = "";
              display(order);
            }
          });
        } else box.innerHTML = "";
        if (!s.customer) {
          if (!offer) {
            try {
              let o = await api("orders/" + s.id, s.rider);
              if (id === rev) display(o);
              if (closed(o)) return;
            } catch {
              if (id === rev)
                $("#state").innerHTML =
                  "<h3>Waiting for an offer</h3><p>Share your location near the restaurant to receive this order.</p>";
            }
          } else $("#state").innerHTML = "<h3>New offer</h3>";
        }
        draw();
      } catch (e) {
        if (rev === id) toast(e.message);
      }
      if (
        id === rev &&
        (!currentOrder?.rider_id || !s.customer) &&
        !closed(currentOrder)
      )
        timer = setTimeout(refresh, 2000);
    }
    refresh();
    clean.push(() => clearTimeout(timer));
  }
  if (page === "support") {
    $$("#ask .tag").forEach(
      (b) =>
        (b.onclick = () => {
          $("#q").value = b.textContent;
          $("#ask").requestSubmit();
        }),
    );
    $("#ask").onsubmit = async (e) => {
      e.preventDefault();
      const reply = $("#answer"),
        b = $("#submit");
      if (b.disabled) return;
      b.disabled = true;
      reply.textContent = "Checking this order…";
      try {
        let result = await api("support/ask", s.customer, {
          order_id: s.id,
          question: $("#q").value,
        });
        reply.innerHTML = `<p>${esc(result.answer)}</p><small>${result.router === "ai_gateway" ? "AI Gateway" : "Local intent model"} · ${label(result.selected_tool)}</small>`;
      } catch (err) {
        reply.textContent = err.message;
      }
      b.disabled = false;
    };
  }
  if (s.customer) subscribe(s, controller.signal);
}
async function showDecision(o, s) {
  const box = $("#decision");
  const notice = $("#earlier");
  if (page === "rider" && (!o.batch || o.rider_id !== s.rider.id)) {
    box.hidden = true;
    delete box.dataset.key;
    return;
  }
  if (!box && (!notice || !o.rider_location?.online)) return;
  const key = [
    o.timeline.at(-1).id,
    o.batch,
    o.surge,
    o.dispatch_status,
    o.batch && o.rider_location?.last_seen,
    o.eta_seconds,
  ].join("-");
  if (box?.dataset.key === key && !notice) return;
  if (box) box.dataset.key = key;
  try {
    const result = await api(
      "orders/" + o.id + "/dispatch",
      page === "rider" ? s.rider : s.customer,
    );
    const { zone, route, phases_seconds: times } = result;
    if (
      notice?.isConnected &&
      route?.earlier_stop &&
      route.extra_seconds != null &&
      !$("#mapnote").classList.contains("paused")
    ) {
      notice.querySelector("span").textContent =
        route.extra_seconds > 0
          ? "Your ETA includes about " +
            Math.ceil(route.extra_seconds / 60) +
            " extra min."
          : "No extra wait is estimated right now.";
    }
    if (!box?.isConnected || box.dataset.key !== key) return;
    box.hidden = false;
    const rows = [];
    if (zone) {
      rows.push(["Area at search", label(zone.level)]);
      rows.push([
        "Waiting / free slots",
        zone.waiting + " / " + zone.free_slots,
      ]);
      rows.push(["Search radius", (zone.radius_m / 1000).toFixed(1) + " km"]);
      if (zone.forecast)
        rows.push(["Next 5 min · forecast", zone.forecast.next_5m + " orders"]);
    }
    if (result.distance_m != null)
      rows.push(["Rider to pickup", result.distance_m + " m"]);
    if (route?.saving_pct != null) {
      rows.push(["Separate trips", Math.round(route.separate_m) + " m"]);
      rows.push(["Shared route", Math.round(route.combined_m) + " m"]);
      rows.push(["Estimated saving", route.saving_pct + "%"]);
    }
    for (const [phase, seconds] of Object.entries(times)) {
      if (seconds != null)
        rows.push([label(phase) + " time", seconds.toFixed(1) + " s"]);
    }
    const reasons = {
      SINGLE: "Individual delivery",
      COMPATIBLE_BATCH: "Shared route",
      BATCH_ENDED: "Shared route ended",
      DETOUR_LIMIT: "Separate trips · delay too long",
      FRESHNESS_LIMIT: "Separate trips · time since food was ready",
      PROMISE_LIMIT: "Separate trips · delivery time protected",
      UNKNOWN_TIMING: "Separate trips · missing timing evidence",
      LOW_SAVING: "Separate trips · too little distance saved",
      NOT_READY: "Separate trips · pickup in progress",
      SEPARATE_SHOPS: "Separate pickups",
      NO_SAVING: "Separate trips · no saving",
      OFFERED: "Awaiting rider",
      NOT_STARTED: "Search starts when food is ready",
    };
    box.innerHTML =
      "<h3>Dispatch decision</h3><p>" +
      esc(reasons[result.decision] || label(result.decision)) +
      "</p>" +
      rows
        .map(
          ([k, v]) =>
            `<div class="row spread sm"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`,
        )
        .join("");
  } catch {
    if (box?.isConnected && box.dataset.key === key) {
      box.hidden = false;
      delete box.dataset.key;
      box.textContent = "Dispatch details unavailable";
    }
  }
}
let currentOrder;
function display(o) {
  if (currentOrder && o.id === currentOrder.id) {
    const previous = currentOrder.timeline.at(-1).id;
    const next = o.timeline.at(-1).id;
    // A slower poll or SSE snapshot must not undo a just-confirmed transition.
    if (next < previous) return;
    if (
      next === previous &&
      Date.parse(o.rider_location?.last_seen) <
        Date.parse(currentOrder.rider_location?.last_seen)
    )
      return;
  }
  const initial = !currentOrder;
  currentOrder = o;
  const s = active,
    eta = o.eta_seconds,
    rider = o.rider_location;
  if (closed(o) && sharing) stopGPS();
  if (closed(o) && $("#sharing")) $("#sharing").style.display = "none";
  const status =
    o.status === "READY"
      ? {
          SEARCHING: "Finding a rider",
          OFFERED: "Offer sent",
          ASSIGNED: "Rider assigned",
        }[o.dispatch_status]
      : label(o.status);
  const info =
    o.status === "PLACED"
      ? o.payment_status === "PENDING"
        ? "Payment pending"
        : "Paid · Waiting for the restaurant"
      : o.status === "ACCEPTED"
        ? "The restaurant is preparing your order."
        : o.status === "READY"
          ? o.rider_id
            ? "Waiting for pickup."
            : o.dispatch_status === "OFFERED"
              ? "The rider has 30 seconds to accept."
              : "Waiting for an eligible rider nearby."
          : o.status === "PICKED_UP"
            ? "The rider has your order."
            : "This delivery is closed.";
  $("#state").innerHTML =
    `<div class="row spread"><span class="tag">${status}</span><strong>₹${o.total.toFixed(2)}</strong></div>
 <p>${info}</p>${rider ? `<div class="estimate">${icon("clock")} ${eta ? "About " + Math.ceil(eta / 60) + " min" : "ETA unavailable"}</div><p class="sm">${rider.online ? "GPS updated" : "Rider offline · Last fix"} ${clock(rider.last_seen)}${o.batch && page === "rider" ? " · Stop " + o.stop_number + " of 2" : ""}</p>` : ""}${o.surge ? '<p class="sm">High demand · Expanded search</p>' : ""}`;
  if (
    o.batch &&
    o.stop_number === 2 &&
    ["customer", "map", "support"].includes(page)
  ) {
    $("#state").insertAdjacentHTML(
      "beforeend",
      `<div id="earlier" role="status">${icon("route")}<div><strong>One stop before yours</strong><span></span></div></div>`,
    );
  }
  showDecision(o, s);
  const next = $("#next");
  let action = "",
    role,
    step;
  if (page === "customer" && o.status === "PLACED") {
    if (o.payment_status === "PENDING")
      action = button("pay", "Confirm test payment", "shield-check", true);
    else
      action =
        '<a href="#restaurant" class="btn primary">Open restaurant →</a>';
    action += '<button id="cancel" class="textlink">Cancel order</button>';
    role = s.customer;
  } else if (page === "restaurant") {
    role = s.restaurant;
    if (o.status === "PLACED" && o.payment_status === "SUCCEEDED") {
      step = "ACCEPTED";
      action = button("step", "Accept order", "check", true);
    }
    if (o.status === "PLACED" && o.payment_status === "PENDING")
      action = '<a class="btn" href="#customer">Go to payment →</a>';
    if (o.status === "ACCEPTED") {
      step = "READY";
      action =
        button("step", "Mark food ready", "store", true) +
        '<button id="cancel" class="textlink">Cancel order</button>';
    }
    if (o.status === "READY")
      action =
        '<a class="btn primary" href="#rider">Open rider workspace →</a>';
  } else if (page === "rider" && o.rider_id === s.rider.id && !closed(o)) {
    role = s.rider;
    step = o.status === "READY" ? "PICKED_UP" : "DELIVERED";
    action = button(
      "step",
      step === "PICKED_UP" ? "Confirm pickup" : "Confirm delivery",
      "check",
      true,
    );
  } else if (page === "map") {
    action = `<p class="sm">Pickup · ${addr(o.pickup)}<br>Drop-off · ${addr(o.delivery)}<br>Rider · ${rider ? addr(rider) : "No assignment"}</p>`;
  } else if (page === "customer")
    action = '<a class="btn" href="#support">Ask about this order →</a>';
  next.innerHTML = action;
  const change = async (status) => {
    let result = await api("orders/" + o.id + "/status", role, { status });
    if (active === s && $("#state")) display(result);
  };
  on("#step", () => change(step));
  on("#cancel", () => {
    if (confirm("Cancel this order?")) return change("CANCELLED");
  });
  on("#pay", async () => {
    await api("payments/eval/" + s.id, s.customer, {});
    toast("Test payment confirmed");
  });
  $("#history").innerHTML =
    "<h3>Order activity</h3>" +
    [...o.timeline]
      .reverse()
      .map(
        (e) =>
          `<div class="event">${icon("circle-check")}<span>${label(e.event)}</span><time>${clock(e.at)}</time></div>`,
      )
      .join("");
  pins(
    o.pickup,
    o.delivery,
    rider || (page === "rider" && !closed(o) ? latest : null),
    initial || !!(rider && !map.getBounds().contains(point(rider))),
  );
  $("#mapnote").classList.remove("paused");
  $("#mapnote").textContent = closed(o)
    ? "Delivery closed"
    : rider
      ? rider.online
        ? "Live rider location"
        : "Last known position"
      : "Restaurant & drop-off";
  draw();
}
async function subscribe(s, signal) {
  let failures = 0;
  function paused(message) {
    if (signal.aborted || closed(currentOrder)) return;
    $("#mapnote").textContent = message;
    $("#mapnote").classList.add("paused");
    const estimate = $("#state .estimate");
    if (estimate) estimate.textContent = "ETA paused";
    const extra = $("#earlier span");
    if (extra) extra.textContent = "";
  }
  while (!signal.aborted) {
    if (!navigator.onLine) {
      paused("Offline · Showing last update");
      await new Promise((resolve) => {
        const resume = () => {
          window.removeEventListener("online", resume);
          signal.removeEventListener("abort", resume);
          resolve();
        };
        window.addEventListener("online", resume);
        signal.addEventListener("abort", resume);
      });
      continue;
    }
    const connection = new AbortController();
    const disconnect = () => connection.abort();
    signal.addEventListener("abort", disconnect);
    window.addEventListener("offline", disconnect);
    // Heartbeats arrive every 12 seconds, including when nothing moves.
    let watchdog,
      retryMs = 0;
    function resetWatchdog() {
      clearTimeout(watchdog);
      watchdog = setTimeout(disconnect, 20000);
    }
    try {
      resetWatchdog();
      const response = await fetch("/api/orders/" + s.id + "/track", {
        headers: {
          Authorization: "Bearer " + s.customer.token,
          Accept: "text/event-stream",
        },
        signal: connection.signal,
      });
      if (response.status === 401 || response.status === 404) {
        paused("Tracking session unavailable");
        toast("This order session is unavailable.");
        return;
      }
      if (!response.ok) {
        retryMs = Number(response.headers.get("Retry-After")) * 1000 || 0;
        throw Error();
      }
      let buf = "",
        reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      while (!signal.aborted) {
        const { done, value } = await reader.read();
        if (done || signal.aborted || connection.signal.aborted) break;
        resetWatchdog();
        failures = 0;
        buf += value;
        let blocks = buf.split("\n\n");
        buf = blocks.pop();
        for (const block of blocks) {
          let line = block.split("\n").find((l) => l.startsWith("data: "));
          if (line) {
            let order = JSON.parse(line.substring(6));
            display(order);
            if (closed(order)) return;
          }
        }
      }
    } catch {
      failures = Math.min(failures + 1, 5);
      paused("Reconnecting to live tracking…");
    } finally {
      clearTimeout(watchdog);
      signal.removeEventListener("abort", disconnect);
      window.removeEventListener("offline", disconnect);
      disconnect();
    }
    if (signal.aborted || closed(currentOrder)) return;
    if (!navigator.onLine) continue;
    const jitter = Math.random() * Math.min(15000, 500 * 2 ** failures);
    await new Promise((r) => setTimeout(r, Math.max(500, retryMs) + jitter));
  }
}
async function route() {
  rev++;
  controller?.abort();
  controller = new AbortController();
  clean.splice(0).forEach((fn) => fn());
  map?.remove();
  map = null;
  markers = [];
  currentOrder = null;
  dialog.close();
  active =
    data.sessions.find((s) => s.id === data.selected) || data.sessions[0];
  page = location.hash.slice(1) || "home";
  if (!["home", "new", "orders", ...Object.keys(choices)].includes(page))
    page = "home";
  if (active && !active.customer && choices[page]) page = "rider";
  if (sharing && page !== "rider") stopGPS();
  document.title =
    (choices[page] ||
      { home: "Live delivery dispatch", orders: "Orders", new: "New delivery" }[
        page
      ]) + " · OpenTomato";
  $$("nav a").forEach((a) =>
    a.classList.toggle(
      "active",
      a.hash ===
        "#" +
          (["new", "restaurant", "customer", "rider"].includes(page)
            ? "orders"
            : page),
    ),
  );
  window.scrollTo(0, 0);
  if (page === "home") render($("#home").innerHTML);
  else if (page === "new") createForm();
  else if (!active) empty();
  else if (page === "orders") await list();
  else workspace();
}
window.addEventListener("hashchange", route);
window.addEventListener("pagehide", stopGPS);
health();
setInterval(health, 120000);
route();
