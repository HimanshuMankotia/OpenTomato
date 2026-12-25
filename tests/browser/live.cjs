const { authenticate } = require("./admin.cjs");
// Fresh, unauthenticated Chromium contexts. Only fault injection is local-only.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

const host = new URL(process.argv[2]);
const local = ["127.0.0.1", "localhost"].includes(host.hostname);
const modes = ["delivery", "expiry", "capacity", "batch"];
const widths = [1366, 390, 320, 1024];

async function checkSize(page, width) {
  await page.setViewportSize({ width, height: 850 });
  await page.evaluate(() => document.fonts.ready);
  const fits = await page.evaluate(
    () => document.documentElement.scrollWidth <= innerWidth,
  );
  assert.ok(fits, "Content overflow at " + width);
}

async function verify(browser, mode, width) {
  const page = await browser.newPage({ viewport: { width, height: 850 } });
  await authenticate(page, host.origin);
  const errors = [];
  const requests = [];
  const interrupted = new Set();
  let dropped = false,
    inFlight = 0,
    overlap = 0,
    late = 0;
  page.on("pageerror", (e) => errors.push(e.name));
  function ready(request) {
    return (
      request.url().endsWith("/status") &&
      request.postDataJSON().status === "READY"
    );
  }
  page.on("request", (request) => {
    if (!request.url().startsWith(host.origin + "/api/")) return;
    requests.push(new URL(request.url()).pathname);
    if (ready(request)) overlap = Math.max(overlap, ++inFlight);
  });
  page.on("response", (r) => {
    if (r.url().startsWith(host.origin + "/api/") && ready(r.request()))
      inFlight--;
    if (r.url().endsWith("/accept") && r.status() === 409) late++;
  });
  // Use the browser's own network stack in hosted checks. Intercepting a
  // stream through a local test proxy can buffer it until terminal status.
  if (local) {
    await page.route("https://tile.openstreetmap.org/**", (r) => r.abort());
    if (mode === "delivery") {
      // Let the real server commit before dropping the response. Also
      // interrupt one position before it reaches the server.
      for (const [name, pattern] of [
        ["create", "**/api/orders"],
        ["payment", "**/api/payments/eval/*"],
        ["ready", "**/api/orders/*/status"],
        ["claim", "**/offers/*/accept"],
        ["fix", "**/riders/*/location"],
      ]) {
        await page.route(pattern, async (route) => {
          if (
            interrupted.has(name) ||
            (name === "ready" && !ready(route.request()))
          )
            return route.continue();
          interrupted.add(name);
          if (name !== "fix") {
            const response = await route.fetch();
            assert.ok(
              response.ok(),
              name + " must commit before losing its reply",
            );
          }
          return route.abort("connectionreset");
        });
      }
      await page.route("**/track", (r) => {
        if (dropped) return r.continue();
        dropped = true;
        return r.abort("connectionreset");
      });
    }
  }
  try {
    if (mode === "delivery") {
      await page.goto(host.origin, { waitUntil: "domcontentloaded" });
      await page.click("#live-demo");
    } else {
      await page.goto(host.origin + "/live.html", {
        waitUntil: "domcontentloaded",
      });
      await page.click(`[data-mode="${mode}"]`);
      assert.ok(
        !requests.some((p) => p.endsWith("/actors")),
        "Preview wrote to the API",
      );
      await page.click("#run");
    }
    await page
      .locator('#phase[data-state="running"], #phase[data-state="error"]')
      .waitFor();
    await page.click("summary");
    await checkSize(page, width);
    await page.waitForFunction(
      () =>
        ["complete", "error", "stopped"].includes(
          document.getElementById("phase").dataset.state,
        ),
      null,
      { timeout: 165000 },
    );
    const detail = await page.locator("#description").textContent();
    const log = await page.locator("#log").innerText();
    assert.equal(
      await page.locator("#phase").getAttribute("data-state"),
      "complete",
      detail + " " + log.slice(-150),
    );
    assert.equal(requests.filter((p) => p.endsWith("/actors")).length, 1);
    assert.ok(requests.some((p) => p.startsWith("/api/payments/eval/")));
    assert.ok(requests.some((p) => p.endsWith("/location")));
    assert.ok(requests.some((p) => p.endsWith("/track")));
    assert.ok(
      log.includes("SSE") && log.includes("MATCH") && log.includes("DELIVERED"),
    );
    assert.ok(
      !/Bearer|eyJ[a-zA-Z0-9_-]{12}|[a-f0-9]{8}-[a-f0-9-]{27}|-?\d+\.\d{5,}/i.test(
        log,
      ),
      "Private data in log",
    );
    assert.ok(
      await page.evaluate(() => !localStorage.length && !sessionStorage.length),
      "Demo persisted browser data",
    );
    const proof = await page.locator("#proof").innerText();
    assert.match(proof, /One assignment event per order/);
    if (mode === "delivery") {
      assert.ok(
        requests.includes("/api/support/ask") &&
          log.includes("get_order_status"),
      );
      assert.match(await page.locator("#support").innerText(), /picked up/);
      if (local) {
        assert.ok(dropped && log.includes("reconnecting"));
        assert.equal(interrupted.size, 5);
        assert.equal(
          requests.filter((p) => p.includes("/payments/eval/")).length,
          1,
        );
        assert.ok(
          log.includes("Recovered committed payment") &&
            log.includes("Recovered committed READY"),
        );
        assert.ok(log.includes("RETRY") && log.includes("200 ·"));
      }
    } else if (mode === "expiry") {
      assert.equal(late, 1);
      assert.match(proof, /OFFER_EXPIRED/);
      assert.ok(Number(proof.match(/after ([\d.]+) s/)[1]) >= 30);
    } else if (mode === "capacity") {
      assert.equal(overlap, 3, "READY requests did not overlap");
      assert.match(proof, /SEARCHING/);
      assert.match(proof, /after release/);
      assert.match(proof, /3 paid and delivered/);
    } else {
      assert.equal((proof.match(/promise margin/g) || []).length, 2);
      assert.match(proof, /Estimated saving/);
      assert.equal(await page.locator(".leaflet-overlay-pane path").count(), 2);
    }
    await checkSize(page, width < 780 ? 1440 : 390);
    assert.deepEqual(errors, []);
    console.log(
      mode,
      width,
      await page.locator("#elapsed").innerText(),
      proof.replaceAll("\n", " "),
    );
  } finally {
    await page.close();
  }
}

async function faults(browser) {
  const page = await browser.newPage({ viewport: { width: 320, height: 800 } });
  const ids = [];
  let block = true,
    first = true;
  await page.route("https://tile.openstreetmap.org/**", (r) => r.abort());
  await page.route("**/api/eval/actors", (route) => {
    if (block)
      return route.fulfill({
        status: 429,
        headers: { "Retry-After": "7" },
        json: { error: { code: "RATE_LIMITED" } },
      });
    return route.continue();
  });
  page.on("response", async (r) => {
    if (r.ok() && r.url().endsWith("/actors"))
      ids.push((await r.json()).riders[0].id);
  });
  await authenticate(page, host.origin);
  await page.goto(host.origin + "/live.html");
  await page.click("#area");
  await page.fill("#lat", "91");
  await page.click(".save");
  assert.ok(await page.locator("#editor").isVisible());
  await page.fill("#lat", "10.2345");
  await page.click(".save");
  await page.click("#run");
  await page.locator('#phase[data-state="error"]').waitFor();
  assert.match(await page.locator("#description").innerText(), /7 seconds/);
  block = false;
  await page.click("#run");
  await page.getByText("Order placed", { exact: true }).first().waitFor();
  await page.locator(".done").first().waitFor();
  await page.click("#run");
  await page.locator('#phase[data-state="stopped"]').waitFor();
  const count = await page.locator("#count").innerText();
  await page.waitForTimeout(1350);
  assert.equal(await page.locator("#count").innerText(), count);
  await page.route("**/api/payments/eval/*", (r) => {
    if (first) {
      first = false;
      return r.fulfill({
        status: 503,
        json: { error: { message: "sensitive-payload" } },
      });
    }
    return r.continue();
  });
  await page.click("#run");
  await page.locator('#phase[data-state="error"]').waitFor();
  assert.equal(new Set(ids).size, 2);
  assert.match(await page.locator("#description").innerText(), /503/);
  assert.ok(
    !(await page.locator("body").innerText()).includes("sensitive-payload"),
  );
  assert.equal(await page.locator("#proof li").count(), 0);
  await page.close();
  console.log(
    "Invalid location, quota, stop, fleet isolation and failed payment checks passed",
  );
}

(async () => {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  try {
    if (local) await faults(browser);
    const selected = process.argv.slice(3);
    const jobs = selected.length ? selected : modes;
    for (const m of jobs) assert.ok(modes.includes(m));
    // Keep load bounded on the hosted service.
    if (local) {
      const results = await Promise.allSettled(
        jobs.map((m) => verify(browser, m, widths[modes.indexOf(m)])),
      );
      for (const r of results) if (r.status === "rejected") throw r.reason;
    } else {
      for (const m of jobs) await verify(browser, m, widths[modes.indexOf(m)]);
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message.slice(0, 350));
  process.exitCode = 1;
});
