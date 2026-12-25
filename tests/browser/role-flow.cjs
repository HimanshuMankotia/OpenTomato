const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { judge } = require("./admin.cjs");

(async () => {
  const base = new URL(process.argv[2]).origin;
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  const near = { latitude: 12.971, longitude: 77.594, accuracy: 9 };
  const errors = [];
  async function enter(role) {
    const context = await browser.newContext({
      viewport: { width: 390, height: 840 },
      geolocation: near,
      permissions: ["geolocation"],
    });
    const page = await context.newPage();
    page.setDefaultTimeout(25000);
    page.on("pageerror", (e) => errors.push(e.name));
    await page.route("https://tile.openstreetmap.org/**", (r) => r.abort());
    await page.goto(base + "/login.html");
    await page.selectOption('[name="role"]', role);
    const { email, password } = judge(role);
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.waitForURL("**/workspace.html");
    return page;
  }
  try {
    const shop = await enter("restaurant");
    await shop.locator('[name="lat"]').fill(String(near.latitude));
    await shop.locator('[name="lng"]').fill(String(near.longitude));
    await shop.getByRole("button", { name: "Save pickup point" }).click();
    await shop.getByText("Position saved.").waitFor();
    const rider = await enter("rider");
    await rider.getByRole("button", { name: "Share live GPS" }).click();
    await rider.getByText("Live GPS sharing is on.").waitFor();
    const buyer = await enter("customer");
    await buyer
      .getByLabel("Drop-off latitude")
      .fill(String(near.latitude + 0.005));
    await buyer
      .getByLabel("Drop-off longitude")
      .fill(String(near.longitude + 0.002));
    await buyer.getByLabel("Order total").fill("123.45");
    await buyer.getByRole("button", { name: "Place order" }).click();
    const item = buyer
      .locator("#deliveries section")
      .filter({ hasText: "123.45" })
      .first();
    await item.getByRole("button", { name: "Confirm test payment" }).click();
    await item.getByRole("button", { name: "Track live" }).click();
    await buyer
      .locator("#tracking-status")
      .getByText(/PLACED/)
      .waitFor();
    await shop.locator("#refresh").click();
    const kitchen = shop
      .locator("#deliveries section")
      .filter({ hasText: "123.45" })
      .first();
    await kitchen.getByRole("button", { name: "Accept order" }).click();
    await kitchen.getByRole("button", { name: "Mark ready" }).click();
    const offer = rider
      .getByRole("button", { name: "Accept offer", exact: true })
      .first();
    for (let tries = 0; tries < 18 && !(await offer.count()); tries++) {
      await rider.locator("#refresh").click();
      await rider.waitForTimeout(800);
    }
    await offer.click();
    await rider
      .getByRole("button", { name: "Confirm pickup", exact: true })
      .first()
      .click();
    await buyer
      .locator("#tracking-status")
      .getByText(/PICKED UP.*ETA \d+/)
      .waitFor();
    const initial = await buyer.locator("#tracking-status").textContent();
    await rider
      .context()
      .setGeolocation({ ...near, latitude: near.latitude + 0.003 });
    await buyer.waitForFunction(
      (prev) => document.querySelector("#tracking-status").textContent !== prev,
      initial,
    );
    const next = await buyer.locator("#tracking-status").textContent();
    assert.ok(
      Number(next.match(/ETA (\d+)/)[1]) <
        Number(initial.match(/ETA (\d+)/)[1]),
    );
    await rider
      .getByRole("button", { name: "Confirm delivery", exact: true })
      .first()
      .click();
    await buyer
      .locator("#tracking-status")
      .getByText(/DELIVERED/)
      .waitFor();
    await rider.getByRole("button", { name: "Stop live GPS" }).click();
    await rider.getByText("Live GPS off.").waitFor();
    assert.deepEqual(errors, []);
    console.log(
      "Private customer, restaurant and rider lifecycle, continuous GPS, SSE ETA and delivery passed",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error.message.split("\n")[0]);
  process.exitCode = 1;
});
