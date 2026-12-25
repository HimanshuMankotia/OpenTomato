import { scenarios, inputs, Run, DemoError } from "./demo-engine.js";

const $ = (id) => document.getElementById(id);
const node = (tag, value) => {
  const el = document.createElement(tag);
  el.textContent = value;
  return el;
};
const duration = (seconds) =>
  Math.floor(seconds / 60) +
  ":" +
  String(Math.floor(seconds % 60)).padStart(2, "0");
const art = {
  delivery:
    "M2 6h11v12H9m-5 0H2v-6m11-3h5l4 5v4h-2m-5 0h-2M2 9h5M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M20 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
  expiry:
    "M10 2h4m-2 0v3m6 2 2-2M12 9v4l3 2M20 13a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
  capacity: "M3 6l9-4 9 4-9 4zM3 12l9 4 9-4M3 18l9 4 9-4",
  batch:
    "M7 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0M21 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0M7 5h10a3.5 3.5 0 0 1 0 7H7a3.5 3.5 0 0 0 0 7h10",
};
const map = L.map("map", {
  scrollWheelZoom: false,
  zoomControl: false,
  zoomSnap: 0.25,
  zoomAnimation: false,
  fadeAnimation: false,
});
L.control.zoom({ position: "topright" }).addTo(map);
const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution:
    '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
});
const marks = L.layerGroup().addTo(map),
  paths = L.layerGroup().addTo(map);
let layout,
  near,
  mode = "delivery",
  source = "",
  active,
  started = false,
  synthetic = false;
let riders = [],
  lastFix = [],
  timer;
function marker(point, kind, label, symbol) {
  const size = kind === "rider" ? 34 : 30;
  // The HTML is a fixed drawing or generated letter, never server content.
  const icon = L.divIcon({
    className: "marker " + kind,
    html: symbol,
    iconSize: [size, size],
  });
  return L.marker(point, {
    icon,
    zIndexOffset: kind === "rider" ? 500 : 0,
    title: label,
    alt: label,
  })
    .bindTooltip(label)
    .addTo(marks);
}
function line(points, confirmed = false) {
  const opts = {
    color: confirmed ? "#16624b" : "#223c32",
    weight: 4,
    opacity: 0.93,
    dashArray: confirmed ? null : "7 8",
    interactive: false,
  };
  L.polyline(points, {
    color: "white",
    weight: 8,
    opacity: 0.85,
    interactive: false,
  }).addTo(paths);
  L.polyline(points, opts).addTo(paths);
}
function draw() {
  const { near, drops, starts } = layout;
  marks.clearLayers();
  paths.clearLayers();
  lastFix = [];
  marker(
    near,
    "shop",
    "Pickup",
    '<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M5 10v11h14V10M2 10l3-7h14l3 7a3 3 0 0 1-5 2 3 3 0 0 1-5 0 3 3 0 0 1-5 0 3 3 0 0 1-5-2ZM10 21v-6h4v6"/></svg>',
  );
  drops.forEach((d, i) => {
    const name = String.fromCharCode(i + 65);
    marker(d, "drop", "Order " + name, name);
    line([near, d]);
  });
  riders = starts.map((point, i) => {
    line([point, near]);
    return marker(point, "rider", "Simulated rider " + (i + 1), "R" + (i + 1));
  });
  frame();
}
function frame() {
  const { near, drops, starts } = layout;
  map.fitBounds([near, ...drops, ...starts], {
    padding: [42, 76],
    maxZoom: 17,
    animate: false,
  });
}
function position({ index, point }) {
  const ts = Date.parse(point.last_seen);
  if (Number.isFinite(ts)) {
    if (ts < (lastFix[index] || 0)) return;
    lastFix[index] = ts;
  }
  riders[index].setLatLng(point);
}
function signal(text, live = false) {
  $("signal").textContent = text;
  $("signal").dataset.live = String(live);
}
function stats() {
  const order = active.orders[active.focus];
  const current = order?.live;
  const eta = order?.connected ? current?.eta_seconds : null;
  const complete =
    active.completed && active.completed === active.orders.length;
  $("estimate-label").textContent =
    active.orders.length > 1 && !complete
      ? "ETA " + order.label.slice(-1)
      : "ETA";
  $("eta").textContent = eta == null ? "—" : duration(eta);
  $("total").textContent = active.orders.length
    ? active.completed + " / " + active.orders.length
    : "—";
  $("peak").textContent = active.riders
    ? active.peak + " / " + active.riders[0].capacity
    : "—";
  if (!complete && order)
    signal(
      order.connected ? "Live SSE · simulated GPS" : "Connecting to tracking",
      order.connected,
    );
}
function step({ index, title, detail, age }) {
  $("headline").textContent = title;
  $("description").textContent = detail;
  [...$("journey").children].forEach((li, i) => {
    if (i < index && !li.classList.contains("done")) {
      li.className = "done";
      li.firstChild.textContent = "✓";
      li.lastChild.textContent = duration(age);
    }
    if (i === index && active) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
  });
}
function log({ type, what, result, at }) {
  const list = $("log");
  const follow = list.scrollHeight - list.scrollTop - list.clientHeight < 30;
  const item = document.createElement("div");
  item.append(
    node("time", at.toFixed(1) + "s"),
    node("strong", type),
    node("span", what),
    node("b", result),
  );
  list.append(item);
  $("count").textContent = list.childElementCount + " events";
  if (follow) list.scrollTop = list.scrollHeight;
}
function update(type, data) {
  switch (type) {
    case "log":
      log(data);
      break;
    case "step":
      step(data);
      break;
    case "position":
      position(data);
      break;
    case "proof":
      $("results").hidden = false;
      $("proof").append(node("li", data));
      break;
    case "route":
      paths.clearLayers();
      line([near, ...data.map((order) => order.delivery)], true);
      break;
    case "support":
      $("support").hidden = false;
      $("support").replaceChildren(
        node("strong", "Support at pickup · "),
        document.createTextNode(data),
      );
      break;
    case "stream":
      if (data.connected && data.live?.rider_location && data.rider != null)
        position({ index: data.rider, point: data.live.rider_location });
      stats();
      break;
    case "stats":
      stats();
      break;
  }
}
function phase(state, label) {
  $("phase").dataset.state = state;
  $("phase").textContent = label;
}
function buttons() {
  for (const button of document.querySelectorAll(".modes button")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    button.disabled = !!active;
  }
  $("area").disabled = !!active;
  $("run").disabled = false;
  $("run").classList.toggle("stop", !!active);
  $("run").textContent = active
    ? "■ Stop demo"
    : started
      ? "↻ Run again"
      : "▶ Run demo";
}
function select(key) {
  mode = key;
  const demo = scenarios[key];
  started = false;
  layout = inputs(mode, near);
  draw();
  $("results").hidden = $("support").hidden = true;
  $("log").replaceChildren();
  $("proof").replaceChildren();
  $("count").textContent = "0 events";
  $("elapsed").textContent = "0:00";
  $("estimate-label").textContent = "ETA";
  $("eta").textContent = $("total").textContent = $("peak").textContent = "—";
  $("clock").textContent = "";
  $("journey").replaceChildren(
    ...demo.steps.map((name, i) => {
      const item = document.createElement("li");
      item.append(node("i", i + 1), node("span", name), node("time", ""));
      return item;
    }),
  );
  phase("idle", "Ready to run");
  step({ index: 0, title: demo.name, detail: demo.intro });
  buttons();
  signal("Preview · simulated GPS");
  $("context").textContent =
    source +
    " · Click the map to move the pickup before a run. Straight lines show estimated distances. No street routing or traffic.";
}
function clock() {
  $("elapsed").textContent = duration(active.age);
  const left = Math.ceil((active.expiry - Date.now()) / 1000);
  $("clock").textContent = active.expiry
    ? left > 0
      ? `~${left}s left`
      : "Awaiting worker"
    : "";
}
async function launch() {
  if (active) {
    active.stop();
    return;
  }
  if (started) select(mode);
  started = true;
  const run = new Run(mode, layout, (type, data) => {
    if (active === run && !run.signal.aborted) update(type, data);
  });
  active = run;
  buttons();
  phase("running", "Running");
  signal("Connecting");
  const end = setTimeout(() => {
    run.trackingError = new DemoError("The run reached its 150-second limit.");
    run.stop();
  }, 150000);
  timer = setInterval(clock, 300);
  try {
    await active.play();
    phase("complete", "Verified");
    signal("Tracking complete", true);
  } catch (error) {
    const stopped = error.name === "AbortError";
    phase(stopped ? "stopped" : "error", stopped ? "Stopped" : "Incomplete");
    signal("Tracking stopped");
    $("headline").textContent = stopped ? "Run stopped" : "Verification paused";
    $("description").textContent =
      (error instanceof DemoError
        ? error.message
        : stopped
          ? "No more inputs will be sent."
          : "Connection interrupted or invalid response.") +
      " A new run uses a separate fleet.";
    $("eta").textContent = "—";
    $("journey")
      .querySelector("[aria-current]")
      ?.removeAttribute("aria-current");
  } finally {
    clearTimeout(end);
    clearInterval(timer);
    $("elapsed").textContent = duration(active.age);
    $("clock").textContent = "";
    active = null;
    buttons();
  }
}
function isPoint(p) {
  return (
    Number.isFinite(p?.lat) &&
    Number.isFinite(p.lng) &&
    Math.abs(p.lat) <= 84 &&
    Math.abs(p.lng) <= 179.9
  );
}
function setPoint(p) {
  if (!isPoint(p)) return;
  near = { lat: p.lat, lng: p.lng };
  source = "Your selected test area";
  synthetic = false;
  if (!map.hasLayer(tiles)) tiles.addTo(map);
  select(mode);
}
async function init() {
  let auto = false;
  try {
    const intent = Number(sessionStorage.getItem("live-start"));
    sessionStorage.removeItem("live-start");
    auto = Date.now() - intent < 30000 && Date.now() >= intent;
  } catch {}
  for (const [key, s] of Object.entries(scenarios)) {
    const button = document.createElement("button");
    button.dataset.mode = key;
    button.disabled = true;
    button.innerHTML = `<span class="symbol" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="${art[key]}"/></svg></span>`;
    const name = node("span", s.name);
    name.append(node("small", s.short));
    button.append(name);
    button.onclick = () => select(key);
    document.querySelector(".modes").append(button);
  }
  try {
    const response = await fetch("/api/area", {
      cache: "no-store",
      signal: AbortSignal.timeout(4500),
    });
    if (response.ok) near = await response.json();
  } catch {}
  if (isPoint(near)) {
    near = {
      lat: Math.round(near.lat * 100) / 100,
      lng: Math.round(near.lng * 100) / 100,
    };
    source = "Approximate area from the network";
    tiles.addTo(map);
  } else {
    // Local servers have no geographic hint. Draw a distance grid instead
    // of suggesting that a generated test point is the visitor's city.
    const values = crypto.getRandomValues(new Uint16Array(2));
    near = {
      lat: (values[0] / 65536) * 100 - 50,
      lng: (values[1] / 65536) * 340 - 170,
    };
    synthetic = true;
    source = "Generated distance grid · no area hint available";
  }
  select(mode);
  $("run").onclick = launch;
  $("area").onclick = () => {
    $("lat").value = near.lat.toFixed(6);
    $("lng").value = near.lng.toFixed(6);
    $("editor").showModal();
  };
  $("dismiss").onclick = () => $("editor").close();
  $("location").onsubmit = (event) => {
    event.preventDefault();
    setPoint({ lat: $("lat").valueAsNumber, lng: $("lng").valueAsNumber });
    $("editor").close();
  };
  map.on("click", ({ latlng }) => {
    if (active || !isPoint(latlng)) return;
    if (synthetic) {
      near = { lat: latlng.lat, lng: latlng.lng };
      select(mode);
    } else setPoint(latlng);
  });
  new ResizeObserver(() => {
    map.invalidateSize();
    frame();
  }).observe($("map"));
  $("engineering").ontoggle = () => {
    $("log").scrollTop = $("log").scrollHeight;
  };
  window.addEventListener("pagehide", () => active?.stop());
  if (auto) launch();
}
if (await window.account.ready) init();
