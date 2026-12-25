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

const cookies = new Map();
async function provision(request, base) {
  const response = await request.post(
    new URL("/api/account/login", base).href,
    {
      data: judge("admin"),
    },
  );
  if (!response.ok())
    throw Error("Admin sign-in returned HTTP " + response.status());
  return (await request.storageState()).cookies;
}

async function authenticate(page, base) {
  const url = new URL(base).origin;
  if (!cookies.has(url))
    cookies.set(url, provision(page.context().request, url));
  await page.context().addCookies(await cookies.get(url));
}

module.exports = { authenticate, judge };
