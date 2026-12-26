const { authenticate } = require("./admin.cjs");
// Exercise the guide and order progress against a disposable local evaluation server.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

async function verify(browser, base, width) {
  const page = await browser.newPage({
    viewport: { width, height: 850 },
    reducedMotion: "reduce",
  });
  page.setDefaultTimeout(12000);
  const errors = [],
    writes = [];
  let checks = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    const { origin, pathname } = new URL(r.url());
    if (origin !== base) return;
    if (r.method() === "POST") writes.push(pathname);
    if (r.url().endsWith("/api/health")) checks++;
  });
  // Tile servers are external and unnecessary for checking local markers.
  await page.route("https://tile.openstreetmap.org/**", (route) =>
    route.abort(),
  );
  const fits = async () =>
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  await page.clock.install();
  await authenticate(page, base);
  await page.goto(base);
  await page.locator("#health.online").waitFor();
  await page.clock.fastForward(600000);
  assert.equal(checks, 1);
  await fits();
  await page.click("#guide");
  const guide = page.getByRole("dialog");
  await guide.getByText("Choose the two stops").waitFor();
  assert.ok(await page.locator("#back").isDisabled());
  await page.click("#forward");
  await guide.getByText("Get the order ready").waitFor();
  await page.click("#back");
  await page.getByRole("button", { name: "Step 3, Rider" }).click();
  await guide.getByText("Take the offer").waitFor();
  await page.click("#forward");
  assert.ok(await page.locator("#forward").isHidden());
  await page.keyboard.press("Escape");
  await guide.waitFor({ state: "hidden" });
  for (const role of ["customer", "restaurant", "rider", "map"]) {
    await page.click('.card[href="#' + role + '"]');
    await page.getByText("No deliveries yet").waitFor();
    await fits();
    await page.click(".brand");
    await page.locator("#guide").waitFor();
  }
  await page.click("#guide");
  await page.getByRole("button", { name: "Step 4, Dispatch" }).click();
  await guide.getByText("New delivery").click();
  await page.click("#example");
  await page.getByText(/Straight-line distance/).waitFor();
  assert.equal(await page.locator(".pin").count(), 2);
  assert.equal(await page.locator(".leaflet-overlay-pane path").count(), 1);
  await fits();
  // A new page rotates its session once. Preview must never create a fleet.
  assert.deepEqual(writes, ["/api/account/refresh"]);
  await page.fill("#total", "198.50");
  await page.click("#place");
  await page.locator("#pay").waitFor();
  assert.equal(
    await page.locator("#journey [aria-current]").textContent(),
    "Placed",
  );
  assert.deepEqual(writes, [
    "/api/account/refresh",
    "/api/eval/actors",
    "/api/orders",
  ]);
  await fits();
  page.once("dialog", (dialog) => dialog.accept());
  await page.click("#cancel");
  await page.locator("#state .tag").getByText("Cancelled").waitFor();
  assert.ok(await page.locator("#journey").isHidden());
  await page.click(".brand");
  assert.deepEqual(errors, []);
  await page.close();
  console.log(
    "Guide, idle traffic, sample stops and cancellation passed at",
    width,
    "px",
  );
}

(async () => {
  const host = new URL(process.argv[2]);
  assert.ok(
    ["127.0.0.1", "localhost"].includes(host.hostname),
    "Use the local test service",
  );
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  try {
    for (const width of [1440, 390, 320])
      await verify(browser, host.origin, width);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
