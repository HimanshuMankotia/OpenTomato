window.account.ready.then((user) => {
if (!user) return;
const $ = (id) => document.getElementById(id);
const metrics = [
  ["orders", "Orders served", ""],
  ["mean_wait", "Mean wait", " min", -1],
  ["p95_wait", "P95 wait", " min", -1],
  ["mean_delivery", "Mean delivery", " min", -1],
  ["km_per_order", "Distance / order", " km", -1],
  ["orders_per_km", "Orders / km", "", 1],
  ["utilization", "Rider utilisation", "%"],
  ["shared_routes", "Shared trips", ""],
  ["borrowed_trips", "Trips from nearby area", ""],
  ["deadline_misses", "Missed targets", "", -1],
  ["duplicate_assignments", "Duplicate assignments", "", -1],
  ["capacity_violations", "Capacity violations", "", -1],
];
function make(parent, tag, text, style) {
  const elem = document.createElement(tag);
  if (text != null) elem.textContent = text;
  if (style) elem.className = style;
  parent.append(elem);
  return elem;
}
let replay;
$("expand").onchange = () => {
  if (replay) render(replay);
};
function render(result) {
  replay = result;
  const selected = $("expand").checked ? result.optimized : result.local_only;
  const a = result.standard.metrics,
    b = selected.metrics;
  $("notice").textContent = [
    result.orders + " orders",
    result.riders + " riders",
    result.scenario + " demand",
    "seed " + result.seed,
  ].join("  ·  ");
  for (const id of ["rows", "checks", "traces", "bars"])
    $(id).replaceChildren();
  for (const [key, label, unit, direction = 0] of metrics) {
    const row = make($("rows"), "tr"),
      delta = b[key] - a[key];
    make(row, "td", label);
    for (const x of [a, b]) make(row, "td", x[key] + unit);
    const number =
      unit === "%" ? delta : a[key] ? (delta / a[key]) * 100 : delta;
    const suffix = unit === "%" ? " pp" : a[key] ? "%" : "";
    make(
      row,
      "td",
      delta
        ? (number > 0 ? "+" : "") + Number(number.toFixed(1)) + suffix
        : "—",
      delta * direction > 0 ? "good" : delta * direction < 0 ? "worse" : "",
    );
  }
  const diff = (1 - b.km_per_order / a.km_per_order) * 100;
  $("saving").parentElement.classList.toggle("longer", diff < 0);
  $("saving").textContent =
    diff === 0
      ? "Same distance"
      : Math.abs(diff).toFixed(1) + "% " + (diff > 0 ? "shorter" : "longer");
  for (const [name, data] of [
    ["Standard", a],
    ["Optimised", b],
  ]) {
    const fig = make($("bars"), "figure"),
      cap = make(fig, "figcaption", name);
    make(cap, "strong", data.km_per_order + " km");
    make(make(fig, "div", null, "track"), "div").style.width =
      (100 * data.km_per_order) / Math.max(a.km_per_order, b.km_per_order) +
      "%";
  }
  $("outcome").textContent =
    b.shared_routes +
    " shared trips. " +
    b.deadline_misses +
    " missed targets, compared with " +
    a.deadline_misses +
    " under standard dispatch.";
  const checks = Object.entries(selected.candidate_checks);
  if (!checks.length)
    make($("checks"), "span", "No other orders ready at dispatch.");
  for (const [name, value] of checks) {
    const row = make(
      $("checks"),
      "div",
      name[0] + name.slice(1).toLowerCase().replaceAll("_", " "),
      "check",
    );
    make(row, "strong", value);
  }
  for (const [label, data] of [
    ["Standard", result.standard],
    ["Optimised", selected],
  ]) {
    const box = make($("traces"), "div");
    make(box, "h3", label);
    const table = make(box, "table"),
      header = make(table, "tr");
    for (const h of ["Time", "Waiting", "Rider", "Orders"])
      make(header, "th", h);
    for (const item of data.trace) {
      const row = make(table, "tr");
      for (const x of [
        item.at + "s",
        item.waiting,
        "R" + item.rider,
        item.orders.join(" + "),
      ])
        make(row, "td", x);
    }
  }
  $("results").hidden = false;
}
async function run(e) {
  e.preventDefault();
  const button = $("run").querySelector("button");
  button.disabled = true;
  $("results").hidden = true;
  $("notice").textContent = "Replaying both policies…";
  try {
    const q = new URLSearchParams({
      scenario: $("scenario").value,
      seed: $("seed").value,
    });
    const response = await fetch("/api/eval/comparison?" + q, {headers: {Authorization: await account.authorization()}});
    if (!response.ok)
      throw Error(
        response.status === 429
          ? "Retry in " + response.headers.get("Retry-After") + " seconds."
          : "Comparison unavailable. Please try again.",
      );
    render(await response.json());
  } catch (err) {
    $("notice").textContent = err.message;
  } finally {
    button.disabled = false;
  }
}
$("run").addEventListener("submit", run);
$("run").requestSubmit();

});
