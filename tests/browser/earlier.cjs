const { authenticate } = require("./admin.cjs");
// Two customers, real evaluation orders, two independent browser contexts.
// Only the viewer's own customer token enters its browser storage.
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { chromium } = require("playwright");

async function run(browser, base, lat, lng) {
  const api = async (path, actor, body) => {
    const headers = { "Content-Type": "application/json" };
    if (actor) headers.Authorization = "Bearer " + actor.token;
    if (path === "orders") headers["Idempotency-Key"] = randomUUID();
    const result = await fetch(base + "/api/" + path, {
      method: body ? "POST" : "GET",
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(20000),
    });
    assert.ok(result.ok, "Evaluation request returned " + result.status);
    return result.json();
  };
  const near = { lat, lng };
  const {
    customers,
    restaurants: [shop],
    riders: [rider],
  } = await api("eval/actors", null, {
    near,
    riders: 1,
    customers: 2,
    restaurants: 1,
    rider_capacity: 2,
  });
  const path = "riders/" + rider.id;
  const errors = [];
  const transition = (o, actor, status) =>
    api("orders/" + o.id + "/status", actor, { status });

  async function ready(customer, offset) {
    const delivery = { lat: lat + offset, lng };
    const o = await api("orders", customer, {
      restaurant_id: shop.id,
      delivery,
      total: 87,
    });
    await api("payments/eval/" + o.id, customer, {});
    await transition(o, shop, "ACCEPTED");
    await transition(o, shop, "READY");
    return {
      id: o.id,
      customer,
      pickup: near,
      delivery,
      exp: Date.now() + 300000,
    };
  }
  async function accept(o) {
    const end = Date.now() + 20000;
    while (Date.now() < end) {
      const { offers } = await api(path + "/offers", rider);
      const offer = offers.find((f) => f.order_id === o.id);
      if (offer)
        return api(path + "/offers/" + offer.offer_id + "/accept", rider, {});
      await new Promise((resolve) => setTimeout(resolve, 450));
    }
    throw Error("No offer before timeout");
  }
  async function viewer(order) {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
    });
    const page = await context.newPage();
    await authenticate(page, base);
    page.on("pageerror", (error) => errors.push(error.name));
    await page.addInitScript((session) => {
      localStorage.setItem(
        "opentomato.v1",
        JSON.stringify({ sessions: [session], selected: session.id }),
      );
    }, order);
    await page.goto(base + "/#customer", { waitUntil: "domcontentloaded" });
    await page.locator("#state .estimate").waitFor();
    return page;
  }
  await api(path + "/location", rider, near);
  const tail = await ready(customers[0], 0.008);
  await accept(tail);
  const last = await viewer(tail);
  assert.equal(await last.locator("#earlier").count(), 0);
  const lead = await ready(customers[1], 0.005);
  await api(path + "/location", rider, near);
  assert.ok((await accept(lead)).batch);
  const first = await viewer(lead);
  await last
    .locator("#earlier")
    .getByText(/includes about 1 extra min/)
    .waitFor();
  assert.equal(await first.locator("#earlier").count(), 0);
  assert.ok(!(await last.locator("#state").innerText()).includes(lead.id));
  assert.ok(
    await last.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await last.click('nav [href="#support"]');
  await last.locator("button.tag").first().click();
  await last
    .locator("#answer")
    .getByText(/stop before yours/)
    .waitFor();
  await last.click('.switcher [href="#customer"]');
  await last.locator("#earlier").waitFor();
  for (const order of [lead, tail]) await transition(order, rider, "PICKED_UP");
  await transition(lead, rider, "DELIVERED");
  await last.locator("#earlier").waitFor({ state: "detached" });
  await last.getByText("The rider has your order.").waitFor();
  await transition(tail, rider, "DELIVERED");
  await last.getByText("This delivery is closed.").waitFor();
  assert.deepEqual(errors, []);
  console.log(
    "Two mobile customer views passed. Only the later stop saw its own extra minute, cleared after the first delivery.",
  );
}

async function main() {
  const [url, y, x] = process.argv.slice(2);
  assert.ok(url && Number.isFinite(Number(y)) && Number.isFinite(Number(x)));
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL || undefined,
  });
  try {
    await run(browser, new URL(url).origin, Number(y), Number(x));
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e.message.slice(0, 250));
  process.exitCode = 1;
});
