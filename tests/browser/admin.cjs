const { readFileSync } = require("node:fs");

function judge(role) {
  const file = process.env.OPENTOMATO_JUDGE_LOGINS;
  if (!file)
    throw Error(
      "Set OPENTOMATO_JUDGE_LOGINS to the private judge credentials file.",
    );
  const row = readFileSync(file, "utf8")
    .split(/\r?\n/)
    .find((line) => line.split(" | ")[0].toLowerCase() === role);
  if (!row) throw Error("Missing private judge credentials for " + role);
  const [, email, password] = row.split(" | ");
  return { email, password };
}

async function authenticate(page, base) {
  const url = new URL(base).origin;
  if (process.env.OPENTOMATO_PUBLIC_JUDGE === "1") {
    await page.goto(url + "/login.html");
    await page.getByRole("button", { name: "Use judge demo credentials" }).click();
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.locator("#live-demo").waitFor();
    return;
  }
  const response = await page.context().request.post(url + "/api/account/login", {
    data: judge("admin"),
  });
  if (!response.ok())
    throw Error("Admin sign-in returned HTTP " + response.status());
}

module.exports = { authenticate, judge };
