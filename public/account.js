const api = async (path, body, options = {}) => {
  const headers = { ...options.headers };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error?.message || "The request failed.");
  return result;
};

const destination = (role) => (role === "admin" ? "/" : "/workspace.html");

async function start() {
  const form = document.getElementById("signin");
  if (form) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("button");
      const notice = document.getElementById("login-notice");
      button.disabled = true;
      notice.textContent = "";
      try {
        const result = await api("account/login", {
          email: form.email.value.trim(),
          password: form.password.value,
        });
        let target = destination(result.role);
        const pending = sessionStorage.getItem("admin-return");
        sessionStorage.removeItem("admin-return");
        if (
          result.role === "admin" &&
          pending &&
          /^\/((?:live|compare)\.html)?(?:#join\/[\w%=-]+)?$/.test(pending)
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
    user = await api("account/session");
  } catch {
    if (role === "admin")
      sessionStorage.setItem("admin-return", location.pathname + location.hash);
    location.replace("/login.html");
    return;
  }
  if ((role === "admin") !== (user.role === "admin")) {
    location.replace(destination(user.role));
    return;
  }
  document.documentElement.classList.remove("locked");
  if (role === "admin") {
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
  localStorage.removeItem("opentomato.v1");
  sessionStorage.removeItem("live-start");
  location.replace("/login.html");
}

window.account = { api, ready: start(), signOut };
window.addEventListener("pageshow", (event) => {
  if (event.persisted && document.documentElement.dataset.require)
    location.reload();
});
