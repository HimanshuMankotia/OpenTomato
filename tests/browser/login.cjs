const assert = require("node:assert/strict");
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
    } else {
      await page.waitForURL("**/workspace.html");
      await page
        .getByRole("heading", { name: new RegExp(role + " workspace", "i") })
        .waitFor();
      for (const url of ["/", "/live.html", "/compare.html"]) {
        await page.goto(base + url);
        await page.waitForURL("**/workspace.html");
      }
      assert.equal(await page.locator("#live-demo").count(), 0);
      assert.equal(
        (await context.request.get(base + "/api/eval/comparison")).status(),
        403,
      );
      const session = await context.request.get(base + "/api/account/session");
      assert.equal((await session.json()).role, role);
    }
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await page.waitForURL("**/login.html");
    assert.equal(
      (await context.request.get(base + "/api/account/session")).status(),
      401,
    );
    assert.deepEqual(errors, []);
    console.log(role, "sign-in, workspace restrictions and sign-out passed");
  } finally {
    await context.close();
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
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error.message.split("\n")[0]);
  process.exitCode = 1;
});
