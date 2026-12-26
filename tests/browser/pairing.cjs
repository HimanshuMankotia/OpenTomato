const { authenticate } = require("./admin.cjs");
// Run against a disposable evaluation cohort. The private pairing URL never goes to the OS clipboard.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

async function verify(browser, base, lat, lng) {
  const errors = [];
  async function cleanPage(width, storageState) {
    const context = await browser.newContext({
      storageState,
      viewport: { width, height: 900 },
      permissions: ["geolocation"],
      geolocation: { latitude: lat, longitude: lng, accuracy: 10 },
    });
    assert.ok(
      (await context.cookies()).every(
        (cookie) => cookie.name === "tomato_refresh",
      ),
    );
    const page = await context.newPage();
    await authenticate(page, base);
    page.setDefaultTimeout(25000);
    page.on("pageerror", (e) => errors.push(e.name));
    await page.addInitScript(() =>
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            window.privateLink = text;
          },
        },
      }),
    );
    return page;
  }
  const customer = await cleanPage(1440),
    rider = await cleanPage(390);
  const response = await customer.goto(base, { waitUntil: "domcontentloaded" });
  assert.equal(response.status(), 200);
  await customer.locator("#health.online").waitFor();
  await customer.locator(".heroart img").evaluate((img) => img.decode());
  const docs = await customer.context().newPage();
  await docs.goto(base + "/docs");
  await docs.locator(".swagger-ui .opblock").first().waitFor();
  assert.ok((await docs.locator(".swagger-ui .opblock").count()) >= 10);
  await docs.close();
  console.log("Public site, API and Swagger rendered in a clean browser");
  const click = (sel) => customer.locator(sel).first().click();
  await click('a[href="#new"]');
  await click("#locate");
  await customer.locator("#drop.chosen").waitFor();
  await customer.locator("#map").click({ position: { x: 512, y: 165 } });
  await customer.fill("#total", "518.50");
  const provisioned = customer.waitForResponse(
    (r) => r.url().endsWith("/api/eval/actors") && r.ok(),
  );
  const created = customer.waitForResponse(
    (r) => r.url().endsWith("/api/orders") && r.status() === 201,
  );
  await click("#place");
  const fleet = await (await provisioned).json();
  const order = await (await created).json();
  await click("#pay");
  await click("#next a");
  await click("#step");
  await customer.getByText("Mark food ready").click();
  await click("#next a");
  await click("#pair");
  await customer.locator("dialog canvas").waitFor();
  await click("#copy");
  const link = await customer.evaluate(() => window.privateLink);
  assert.ok(link?.startsWith(base + "/#join/"));
  await click("#close");
  await click('nav [href="#map"]');
  const observer = await cleanPage(820);
  const session = {
    id: order.id,
    customer: fleet.customers[0],
    pickup: order.pickup,
    delivery: order.delivery,
    exp: Date.now() + 21590000,
  };
  await observer.goto(
    base +
      "/#watch/" +
      encodeURIComponent(
        Buffer.from(JSON.stringify(session)).toString("base64"),
      ),
  );
  await observer.waitForURL("**/#customer");
  await observer.locator('nav [href="#map"]').click();
  await observer.locator("#history .event").first().waitFor();
  await rider.goto(link, { waitUntil: "domcontentloaded" });
  await rider.waitForURL("**/#rider");
  await rider.locator("#gps").click();
  await rider.locator("#take").click();
  await rider.getByText("Confirm pickup").click();
  await customer.locator(".estimate").waitFor();
  await customer.getByText("The rider has your order.").waitFor();
  await observer.getByText("The rider has your order.").waitFor();
  await customer.locator("#decision").getByText("Rider to pickup").waitFor();
  await customer.locator("#decision").getByText("Kitchen time").waitFor();
  await customer.context().setOffline(true);
  await customer.getByText("Offline · Showing last update").waitFor();
  await customer.getByText("ETA paused").waitFor();
  // Drop one real browser upload before it reaches the API, then let the
  // original GPS loop deliver a fresh reading without a second permission tap.
  await rider.route(
    "**/location",
    (route) => route.abort("internetdisconnected"),
    { times: 1 },
  );
  await rider.context().setGeolocation({
    latitude: lat + 0.001,
    longitude: lng + 0.001,
    accuracy: 11,
  });
  const formatted = [lat + 0.001, lng + 0.001]
    .map((n) => n.toFixed(5))
    .join(", ");
  await rider
    .locator("#gpsnote")
    .getByText(/retrying automatically/i)
    .waitFor();
  await observer
    .locator("#next")
    .getByText(formatted, { exact: false })
    .waitFor();
  assert.equal(
    await customer
      .locator("#next")
      .getByText(formatted, { exact: false })
      .count(),
    0,
  );
  const resumed = customer.waitForResponse(
    (r) => r.url().endsWith("/track") && r.status() === 200,
  );
  await customer.context().setOffline(false);
  await resumed;
  await customer
    .locator("#next")
    .getByText(formatted, { exact: false })
    .waitFor();
  await customer.locator("#state .estimate").getByText(/About/).waitFor();
  assert.deepEqual(
    await customer.locator("#history .event").allTextContents(),
    await observer.locator("#history .event").allTextContents(),
  );
  assert.equal(
    await rider.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    true,
  );
  console.log(
    "Paired mobile rider recovered a lost GPS upload. Two SSE viewers agreed after one reconnected.",
  );
  await rider.getByText("Confirm delivery").click();
  await customer.getByText("This delivery is closed.").waitFor();
  await observer.getByText("This delivery is closed.").waitFor();
  await rider.locator("#sharing").waitFor({ state: "hidden" });
  await customer.click('nav [href="#support"]');
  await click("button.tag");
  await customer.locator("#answer small").waitFor();
  assert.match(await customer.locator("#answer").innerText(), /delivered/i);
  assert.equal(errors.length, 0);
  console.log("Delivery and support verified without browser errors");
}

async function main() {
  const [url, y, x] = process.argv.slice(2);
  const lat = Number(y),
    lng = Number(x);
  if (!url || !Number.isFinite(lat) || !Number.isFinite(lng))
    throw Error("Pass an evaluation URL, test latitude and longitude.");
  const browser = await chromium.launch({
    headless: true,
    channel: process.env.BROWSER_CHANNEL || undefined,
  });
  try {
    await verify(browser, new URL(url).origin, lat, lng);
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(
    e.message.replace(/#(?:join|watch)\/[^\s]+/g, "[private link]").slice(0, 250),
  );
  process.exitCode = 1;
});
