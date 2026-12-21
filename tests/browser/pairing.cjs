// Run against a disposable evaluation cohort. The private pairing URL never goes to the OS clipboard.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

async function verify(browser, base, lat, lng) {
  const errors = [];
  async function cleanPage(width) {
    const context = await browser.newContext({
      viewport: { width, height: 900 },
      permissions: ["geolocation"],
      geolocation: { latitude: lat, longitude: lng, accuracy: 10 },
    });
    assert.equal((await context.cookies()).length, 0);
    const page = await context.newPage();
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
  await click("#place");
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
  await rider.goto(link, { waitUntil: "domcontentloaded" });
  assert.ok(rider.url().endsWith("/#rider"));
  await rider.locator("#gps").click();
  await rider.locator("#take").click();
  await rider.getByText("Confirm pickup").click();
  await customer.locator(".estimate").waitFor();
  await customer.getByText("The rider has your order.").waitFor();
  await rider
    .context()
    .setGeolocation({
      latitude: lat + 0.001,
      longitude: lng + 0.001,
      accuracy: 11,
    });
  const formatted = [lat + 0.001, lng + 0.001]
    .map((n) => n.toFixed(5))
    .join(", ");
  await customer
    .locator("#next")
    .getByText(formatted, { exact: false })
    .waitFor();
  assert.equal(
    await rider.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    true,
  );
  console.log(
    "Paired mobile viewport, offer, pickup and updated rider coordinates received via SSE",
  );
  await rider.getByText("Confirm delivery").click();
  await customer.getByText("This delivery is closed.").waitFor();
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
    e.message.replace(/#join\/[^\s]+/g, "[private link]").slice(0, 250),
  );
  process.exitCode = 1;
});
