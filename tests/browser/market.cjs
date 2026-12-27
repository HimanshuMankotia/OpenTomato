const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const { judge } = require("./admin.cjs");

async function run() {
  const base = new URL(process.argv[2]).origin;
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  const errors = [];
  const rows = fs
    .readFileSync(process.env.KITCHEN_LOGINS, "utf8")
    .trim()
    .split(/\r?\n/);
  assert.equal(rows.length, 20);
  async function enter(role, row, width = 390) {
    const page = await browser.newPage({
      viewport: { width, height: 860 },
      permissions: ["geolocation"],
      geolocation: { latitude: 12.9786, longitude: 77.641, accuracy: 10 },
    });
    page.setDefaultTimeout(20000);
    page.on("pageerror", (e) => {
      errors.push(e.message.split("\n")[0]);
      console.error(errors.at(-1));
    });
    page.on("response", (r) => {
      if (r.url().startsWith(base + "/api/") && r.status() >= 400)
        console.log(role, new URL(r.url()).pathname, r.status());
    });
    const [, email, password] = row ? row.split(" | ") : [];
    const login = row ? { email, password } : judge(role);
    if (role === "customer") {
      await page.goto(base);
      assert.equal((await page.request.get(base + "/api/market/kitchens")).status(), 401);
      assert.equal((await page.request.post(base + "/api/orders", { data: {} })).status(), 401);
      await page.getByRole("link", { name: "Browse Menus" }).click();
      await page.waitForURL("**/login.html?browse=menus");
      assert.equal(await page.locator('[name="role"]').inputValue(), "customer");
    } else {
      await page.goto(base + "/login.html", { waitUntil: "domcontentloaded" });
      await page.selectOption('[name="role"]', role);
    }
    await page.getByLabel("Email").fill(login.email);
    await page.getByLabel("Password").fill(login.password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    if (role === "admin") {
      await page.getByRole("link", { name: "Operations" }).click();
      await page.locator("#counts strong").first().waitFor();
    } else
      await page
        .locator("#sync")
        .getByText(/Updated/)
        .waitFor();
    return page;
  }
  try {
    const customer = await enter("customer", null, 1366);
    const city = customer.getByLabel("City", { exact: true });
    const search = customer.getByRole("searchbox");
    await city.waitFor();
    assert.equal(await city.inputValue(), "");
    assert.equal(await customer.locator(".kitchen-card").count(), 20);
    const groups = customer.locator(".market-map .city-icon");
    await groups.first().waitFor();
    assert.equal(await groups.count(), 4);
    await customer.locator('.city-icon[title^="Delhi"]').click();
    assert.equal(await city.inputValue(), "Delhi");
    assert.equal(await customer.locator(".market-map .kitchen-icon").count(), 5);
    await city.selectOption("");
    if (process.env.MARKET_CAPTURE)
      await customer.screenshot({ path: ".local/customer-catalog.png" });
    for (const name of ["Mumbai", "Delhi", "Hyderabad", "Bengaluru"]) {
      await city.selectOption(name);
      assert.equal(await customer.locator(".kitchen-card").count(), 5);
      assert.equal(
        await customer.locator(".market-map .kitchen-icon").count(),
        5,
      );
    }
    await city.selectOption("");
    assert.equal(await customer.locator(".kitchen-card").count(), 20);
    await city.selectOption("Bengaluru");
    await search.fill("Ghee podi dosa");
    assert.equal(await customer.locator(".kitchen-card").count(), 1);
    await customer.locator(".kitchen-icon").click();
    await customer.getByRole("button", { name: "Add Ghee podi dosa" }).click();
    customer.once("dialog", (dialog) => dialog.dismiss());
    await city.selectOption("Mumbai");
    assert.equal(await city.inputValue(), "Bengaluru");
    assert.equal(await customer.locator(".basket .primary").count(), 1);
    await customer.getByRole("button", { name: "Use my location" }).click();
    console.log(
      "20 kitchens across four cities and customer map search passed",
    );
    const shop = await enter("restaurant", rows[0]);
    const other = await enter("restaurant", rows[1]);
    const admin = await enter("admin", null, 1280);
    const ride = await enter("rider");
    await ride.getByRole("button", { name: "Share live GPS" }).click();
    await ride.getByText("Live GPS sharing is on.").waitFor();
    const result = customer.waitForResponse(
      (r) =>
        r.url() === base + "/api/orders" && r.request().method() === "POST",
    );
    await customer.locator(".basket .primary").click();
    const res = await result;
    assert.equal(res.status(), 201);
    const order = await res.json();
    assert.equal(order.total, 145);
    const id = order.id.slice(0, 8);
    const own = (p) => p.locator("#deliveries section").filter({ hasText: id });
    const press = (p, name) =>
      own(p).getByRole("button", { name, exact: true }).click();
    await press(customer, "Confirm test payment");
    await press(customer, "Track live");
    await own(shop)
      .getByText(/Ghee podi dosa/)
      .waitFor();
    await other.locator("#refresh").click();
    assert.equal(await own(other).count(), 0);
    await press(shop, "Accept order");
    await press(shop, "Mark ready");
    await ride
      .locator("#offer-alert")
      .getByText(/simulated payout/)
      .waitFor();
    await press(ride, "Accept offer");
    const nav = (name) => own(ride).getByRole("link", { name });
    await nav("Navigate to pickup").waitFor();
    assert.equal(
      new URL(
        await nav("Navigate to pickup").getAttribute("href"),
      ).searchParams.get("destination"),
      [order.pickup.lat, order.pickup.lng].join(","),
    );
    await press(ride, "Confirm pickup");
    await nav("Navigate to drop-off").waitFor();
    assert.equal(
      new URL(
        await nav("Navigate to drop-off").getAttribute("href"),
      ).searchParams.get("destination"),
      [order.delivery.lat, order.delivery.lng].join(","),
    );
    await customer
      .locator("#tracking-status")
      .getByText(/PICKED UP/)
      .waitFor();
    await press(ride, "Confirm delivery");
    await customer
      .locator("#tracking-status")
      .getByText(/DELIVERED/)
      .waitFor();
    await admin
      .locator(".activity-row")
      .filter({ hasText: id })
      .filter({ hasText: "DELIVERED" })
      .click();
    await admin
      .locator("#event-view")
      .getByText(/DELIVERED/)
      .waitFor();
    for (const p of [ride, shop, customer, admin]) {
      await p.setViewportSize({ width: 390, height: 844 });
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Mobile overflow " + new URL(p.url()).pathname,
      );
    }
    assert.deepEqual(errors, []);
    console.log(
      "Paid checkout, kitchen isolation, live offer, payout, navigation, SSE, delivery and admin events passed",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(
    e.message.slice(0, 230),
    e.stack.split("\n").find((line) => line.includes("market.cjs:")),
  );
  process.exitCode = 1;
});
