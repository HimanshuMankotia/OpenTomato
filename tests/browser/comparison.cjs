const { authenticate } = require("./admin.cjs");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  try {
    const base = process.argv[2];
    for (const width of [1366, 390]) {
      const context = await browser.newContext({
        viewport: { width, height: 900 },
      });
      const tab = await context.newPage();
      await authenticate(tab, base);
      const errors = [];
      tab.on("pageerror", (e) => errors.push(e.message));
      await tab.goto(base);
      await tab.getByText("Compare dispatch policies").click();
      await tab.locator("#results").waitFor({ state: "visible" });
      assert.equal(await tab.locator("#rows tr").count(), 12);
      const baseline = await tab.locator("#rows").innerText();
      assert.match(baseline, /Orders served\s+48\s+48/);
      if (process.env.CAPTURE)
        await tab.screenshot({
          path: process.env.CAPTURE + "top" + width + ".png",
        });
      await tab.uncheck("#expand");
      assert.notEqual(await tab.locator("#rows").innerText(), baseline);
      await tab.check("#expand");
      assert.equal(await tab.locator("#rows").innerText(), baseline);
      await tab.locator("details summary").first().click();
      assert.equal(await tab.locator("#traces table").count(), 2);
      assert.ok(
        await tab.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      if (process.env.CAPTURE)
        await tab.screenshot({ path: process.env.CAPTURE + width + ".png" });
      await tab.selectOption("#scenario", "opposite");
      await tab.fill("#seed", "105");
      await tab.getByText("Run comparison").click();
      await tab
        .locator("#notice")
        .getByText(/opposite demand.*105/)
        .waitFor();
      assert.notEqual(await tab.locator("#rows").innerText(), baseline);
      await tab.selectOption("#scenario", "rush");
      await tab.fill("#seed", "42");
      await tab.getByText("Run comparison").click();
      await tab
        .locator("#notice")
        .getByText(/rush demand.*42/)
        .waitFor();
      assert.equal(await tab.locator("#rows").innerText(), baseline);
      assert.deepEqual(errors, []);
      await context.close();
      console.log("Comparison replay verified at", width, "px");
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
