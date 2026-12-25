(async () => {
  const user = await account.ready;
  if (user?.role !== "admin") return;
  const refresh = document.getElementById("reload");
  const summary = document.getElementById("delay-summary");
  const table = document.getElementById("delay-orders");
  async function load() {
    refresh.disabled = true;
    try {
      const { orders } = await account.api("ops/delays");
      table.replaceChildren(
        ...orders.map((order) => {
          const row = document.createElement("tr");
          for (const value of [
            order.id,
            order.status,
            order.delay_reason,
            order.surge ? "Yes" : "No",
          ]) {
            const cell = document.createElement("td");
            cell.textContent = value.replaceAll("_", " ");
            row.append(cell);
          }
          return row;
        }),
      );
      summary.textContent = orders.length
        ? orders.length + " open orders"
        : "No open orders.";
    } catch (error) {
      table.replaceChildren();
      summary.textContent = error.message;
    } finally {
      refresh.disabled = false;
    }
  }
  refresh.onclick = load;
  await load();
})();
