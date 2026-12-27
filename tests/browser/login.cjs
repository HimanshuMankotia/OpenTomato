const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { chromium } = require("playwright");
const { judge } = require("./admin.cjs");

async function verify(browser, base, role, width) {
  const context = await browser.newContext({
    viewport: { width, height: 840 },
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.name));
  const denied = [];
  const feature = (request) =>
    /\/api\/(eval\/|orders|support\/|riders\/)/.test(request.url());
  page.on("request", (request) => {
    if (feature(request)) denied.push(request.method());
  });
  try {
    await page.goto(base + "/live.html");
    await page.waitForURL("**/login.html");
    assert.deepEqual(denied, []);
    const { email, password } = judge(role);
    await page.getByLabel("Sign in as").selectOption(role);
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    if (role === "admin") {
      await page.waitForURL("**/live.html");
      await page.locator('[data-mode="delivery"]').waitFor();
      await page.goto(base);
      await page.locator("#live-demo").waitFor();
      await page
        .getByRole("link", { name: "Compare dispatch policies" })
        .click();
      await page.locator("#rows tr").first().waitFor();
      await page.goto(base + "/delays.html");
      await page.getByRole("heading", { name: "Delivery delays" }).waitFor();
      await page
        .locator("#delay-summary")
        .getByText(/open orders/)
        .waitFor();
    } else {
      await page.waitForURL("**/workspace.html");
      await page
        .getByRole("heading", { name: new RegExp(role + " workspace", "i") })
        .waitFor();
      for (const url of ["/", "/live.html", "/compare.html"]) {
        await page.goto(base + url);
        await page.waitForURL("**/workspace.html");
        await page
          .getByRole("heading", { name: new RegExp(role + " workspace", "i") })
          .waitFor();
      }
      assert.equal(await page.locator("#live-demo").count(), 0);
      assert.equal(
        (
          await context.request.get(base + "/api/eval/comparison", {
            headers: {
              Authorization: await page.evaluate(() => account.authorization()),
            },
          })
        ).status(),
        403,
      );
    }
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const headers = {
      Authorization: await page.evaluate(() => account.authorization()),
    };
    const sessionUrl = base + "/api/account/session";
    const current = await context.request.get(sessionUrl, { headers });
    assert.equal((await current.json()).role, role);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await page.waitForURL("**/login.html");
    assert.equal(
      (await context.request.get(sessionUrl, { headers })).status(),
      401,
    );
    assert.deepEqual(errors, []);
    console.log(role, "sign-in, workspace restrictions and sign-out passed");
  } catch (error) {
    throw Error(
      role +
        " at " +
        new URL(page.url()).pathname +
        " · " +
        error.message.split("\n")[0],
    );
  } finally {
    await context.close();
  }
}

async function verifySignup(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 840 } });
  const email = `practice-${randomUUID()}@example.test`;
  const password = randomUUID();
  async function enter(button) {
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: button, exact: true }).click();
    await page.waitForURL("**/workspace.html");
  }
  try {
    await page.goto(base);
    await page.getByRole("link", { name: "Browse Menus", exact: true }).click();
    await page.getByRole("link", { name: "Create a demo account" }).click();
    await page.getByRole("heading", { name: "Create demo account" }).waitFor();
    assert.equal(await page.locator('select option[value="admin"]').count(), 0);
    await enter("Create demo account");
    await page.getByRole("button", { name: "Open my test kitchen" }).waitFor();
    assert.equal(await page.locator(".kitchen-card").count(), 20);
    await page.getByRole("button", { name: "Open my test kitchen" }).click();
    await page.locator(".basket h3").getByText("Dose & Co").waitFor();
    for (const role of ["restaurant", "rider"]) {
      await page.getByRole("button", { name: "Sign out", exact: true }).click();
      await page.waitForURL("**/login.html");
      await page.getByLabel("Sign in as").selectOption(role);
      await enter("Sign in");
      await page.getByRole("heading", { name: new RegExp(role + " workspace", "i") }).waitFor();
    }
    console.log("Self-service signup and Customer, Restaurant and Rider access passed");
  } finally {
    await page.close();
  }
}

async function verifyGuest(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 840 } });
  try {
    await page.goto(base);
    for (const width of [320, 390, 1366]) {
      await page.setViewportSize({ width, height: 840 });
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        "Homepage overflows at " + width,
      );
    }
    await page.setViewportSize({ width: 390, height: 840 });
    assert.equal(
      await page.getByRole("link", { name: "Open API docs" }).getAttribute("href"),
      "/docs",
    );
    assert.ok(await page.getByRole("link", { name: "Browse Menus" }).isVisible());
    assert.equal(await page.getByRole("link", { name: "Operations" }).count(), 0);
    await page.getByRole("link", { name: "Open judge demo" }).click();
    await page.waitForURL("**/login.html");
    assert.equal(await page.getByLabel("Sign in as").inputValue(), "admin");
    await page.locator(".signin > #fill-demo").waitFor();
    await page
      .getByRole("button", { name: "Use judge demo credentials" })
      .click();
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.waitForURL("**/live.html");
    await page.locator('[data-mode="delivery"]').waitFor();
    await page.goto(base);
    await page.locator("#live-demo").waitFor();
    const cookie = async () => {
      const cookies = await page.context().cookies(base + "/api/account/refresh");
      const refresh = cookies.find((item) => item.name === "tomato_refresh");
      assert.ok(refresh?.httpOnly);
      assert.equal(refresh.sameSite, "Strict");
      assert.equal(refresh.path, "/api/account");
      if (base.startsWith("https://")) assert.ok(refresh.secure);
      const remaining = refresh.expires - Date.now() / 1000;
      assert.ok(remaining > 6 * 86400 && remaining <= 7 * 86400 + 5);
      return refresh.value;
    };
    const before = await cookie();
    await page.reload();
    await page.locator("#live-demo").waitFor();
    // Use a boolean assertion so failures never print cookie or bearer values.
    assert.ok((await cookie()) !== before, "Reload must rotate the refresh token");
    assert.equal(await page.evaluate(async () => (await account.ready).expires_in), 600);
    const headers = {
      Authorization: await page.evaluate(() => account.authorization()),
    };
    assert.equal(
      (await page.request.get(base + "/api/ops/delays", { headers })).status(),
      403,
    );
    await page.goto(base + "/delays.html");
    await page.waitForURL((url) => url.pathname === "/");
    assert.equal(
      await page.getByRole("link", { name: "Operations", exact: true }).count(),
      0,
    );
    assert.ok(await page.evaluate(() => !localStorage.length));
    console.log(
      "Public judge login opens demos and cannot read private operations",
    );
  } finally {
    await page.close();
  }
}

(async () => {
  const base = new URL(process.argv[2]).origin;
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  try {
    for (const [role, width] of [
      ["admin", 1366],
      ["customer", 390],
      ["restaurant", 320],
      ["rider", 390],
    ])
      await verify(browser, base, role, width);
    await verifyGuest(browser, base);
    await verifySignup(browser, base);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error.message.split("\n")[0]);
  process.exitCode = 1;
});
