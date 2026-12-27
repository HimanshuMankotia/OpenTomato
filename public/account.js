let access,
  accessUntil = 0,
  refreshing;
const adminMode = (role) => role === "admin" || role === "demo";

const api = async (path, body, options = {}) => {
  const headers = { ...options.headers };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (
    [
      "account/session",
      "account/pickup",
      "account/restaurants",
      "eval/comparison",
      "ops/delays",
    ].includes(path.split("?")[0])
  )
    headers.Authorization = await authorization();
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
    keepalive: path === "account/refresh" || path === "account/logout",
  });
  const result = await response.json();
  if (!response.ok) {
    const error = Error(result.error?.message || "The request failed.");
    error.status = response.status;
    throw error;
  }
  return result;
};

const destination = (role) => (adminMode(role) ? "/" : "/workspace.html");

function remember(user) {
  access = user;
  accessUntil = Date.now() + user.expires_in * 1000;
  return user;
}

async function refresh() {
  if (access && Date.now() < accessUntil - 15000) return access;
  if (!refreshing) {
    const rotate = () => api("account/refresh", {}).then(remember);
    refreshing = (
      navigator.locks
        ? navigator.locks.request("opentomato-refresh", rotate)
        : rotate()
    ).finally(() => (refreshing = null));
  }
  return refreshing;
}

async function authorization() {
  return "Bearer " + (await refresh()).token;
}

async function start() {
  const form = document.getElementById("signin");
  if (form) {
    const params = new URLSearchParams(location.search);
    const signup = params.get("create") === "1";
    const browse = params.get("browse") === "menus";
    if (browse || signup) sessionStorage.removeItem("admin-return");
    const pending = sessionStorage.getItem("admin-return");
    const walkthrough = pending === "/live.html";
    const description = document.getElementById("signin-description");
    const defaultDescription = description.textContent;
    const demo = document.getElementById("fill-demo");
    const submit = form.querySelector('button[type="submit"]');
    if (signup) {
      document.title = "Create demo account · OpenTomato";
      document.getElementById("signin-title").textContent = "Create demo account";
      document.getElementById("role-label").textContent = "Start as";
      const accountOption = document.getElementById("account-option");
      accountOption.querySelector("span").textContent = "Already have an account?";
      const option = accountOption.querySelector("a");
      option.href = "/login.html";
      option.textContent = "Sign in";
      form.role.querySelector('option[value="admin"]').remove();
      form.password.minLength = 12;
      form.password.autocomplete = "new-password";
      form.password.placeholder = "At least 12 characters";
      submit.textContent = "Create demo account";
      document.querySelector(".guest-login").hidden = true;
    }
    const updateDescription = () => {
      if (signup) {
        description.textContent =
          "Choose a demo email and password. Use the same login for Customer, Restaurant and Rider. No email is sent.";
      } else if (walkthrough && form.role.value === "admin") {
        description.textContent =
          "Use the judge demo credentials, then sign in to open the four live scenarios.";
      } else if (browse && form.role.value === "customer") {
        description.textContent =
          "Sign in with your customer account to search kitchens and dishes across all cities.";
      } else {
        description.textContent = defaultDescription;
      }
    };
    if (walkthrough) {
      form.role.value = "admin";
      form.before(demo);
    } else if (browse) {
      form.role.value = "customer";
    }
    updateDescription();
    form.role.addEventListener("change", updateDescription);
    demo.onclick = () => {
      form.role.value = "admin";
      updateDescription();
      form.email.value = "judge@opentomato.demo";
      form.password.value = "OpenTomato-Guest-Demo";
      form.querySelector('button[type="submit"]').focus();
    };
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("button");
      const notice = document.getElementById("login-notice");
      button.disabled = true;
      notice.textContent = "";
      try {
        const result = await api(signup ? "account/signup" : "account/login", {
          email: form.email.value.trim(),
          password: form.password.value,
          role: form.role.value,
        });
        let target = destination(result.role);
        sessionStorage.removeItem("admin-return");
        if (
          adminMode(result.role) &&
          pending &&
          /^\/((?:live|compare|delays)\.html)?$/.test(pending)
        )
          target = pending;
        location.replace(target);
      } catch (error) {
        notice.textContent = error.message;
        button.disabled = false;
      }
    });
    return;
  }

  const role = document.documentElement.dataset.require;
  let user;
  try {
    user = await refresh();
  } catch {
    if (document.documentElement.hasAttribute("data-public-home")) return;
    if (role !== "member")
      sessionStorage.setItem("admin-return", location.pathname);
    location.replace("/login.html");
    return;
  }
  if (role === "operations" && user.role !== "admin") {
    location.replace(destination(user.role));
    return;
  }
  if ((role !== "member") !== adminMode(user.role)) {
    location.replace(destination(user.role));
    return;
  }
  document.querySelector(".public-home")?.remove();
  document.documentElement.classList.remove("locked");
  if (role !== "member") {
    if (
      user.role === "admin" &&
      role === "admin" &&
      location.pathname === "/"
    ) {
      const operations = document.createElement("a");
      operations.className = "btn operations-link";
      operations.href = "/delays.html";
      operations.textContent = "Operations";
      operations.title = "All orders and live delivery dashboard";
      document.querySelector("header .wrap").append(operations);
    }
    const button = document.createElement("button");
    button.className = "btn";
    button.textContent = "Sign out";
    button.addEventListener("click", signOut);
    document.querySelector("header .wrap").append(button);
  }
  return user;
}

async function signOut() {
  await api("account/logout", {});
  access = null;
  accessUntil = 0;
  localStorage.removeItem("opentomato.v1");
  sessionStorage.removeItem("live-start");
  location.replace("/login.html");
}

window.account = { api, authorization, ready: start(), signOut };
window.addEventListener("pageshow", (event) => {
  if (event.persisted && document.documentElement.dataset.require)
    location.reload();
});
