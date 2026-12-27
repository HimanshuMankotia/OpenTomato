// Shared view helpers. Catalog and order text always enter the DOM as text.
const market = (() => {
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const money = (amount) => "₹" + Number(amount).toLocaleString("en-IN");
  const photo = (index) => {
    const node = el("div", undefined, "food-photo");
    node.style.backgroundPosition =
      ((index % 4) * 100) / 3 + "% " + (Math.floor(index / 4) * 100) / 3 + "%";
    return node;
  };
  function mapAt(node) {
    const map = L.map(node, { scrollWheelZoom: false });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution:
        '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map);
    return map;
  }
  const coords = (k) => [k.lat, k.lng];
  function field(name, value, type = "text") {
    const input = el("input");
    input.required = true;
    input.type = type;
    input.setAttribute("aria-label", name);
    input.placeholder = name;
    input.value = value;
    return input;
  }
  async function browse({ api, button, notice, actions, locate, refresh }) {
    const { kitchens, practice_kitchen_id: practiceKitchenId } =
      await api("market/kitchens");
    if (!kitchens.length) return;
    const root = el("div", undefined, "market");
    actions.prepend(root);
    const title = el("h2", "What’s cooking?");
    const search = field("Search dishes, kitchens or areas", "", "search");
    const city = el("select");
    city.setAttribute("aria-label", "City");
    function updateCities() {
      const current = city.value;
      const cities = new Set(kitchens.map((k) => k.city));
      city.replaceChildren(
        new Option("All cities", ""),
        ...Array.from(cities, (name) => new Option(name, name)),
      );
      if (cities.has(current)) city.value = current;
    }
    updateCities();
    const toolbar = el("div", undefined, "market-tools");
    toolbar.append(
      city,
      search,
      button("Use my location", async () => {
        const p = await locate();
        if (busy || !kitchens.length) return;
        const nearest = [...kitchens].sort(
          (a, b) => map.distance(coords(a), p) - map.distance(coords(b), p),
        )[0];
        if (selected && selected.city !== nearest.city) {
          if (
            cart.size &&
            !confirm("Switch to the closest city and clear this cart?")
          )
            return;
          selected = null;
          cart.clear();
        }
        city.value = nearest.city;
        selectPoint(p);
        render();
      }),
    );
    const grid = el("div", undefined, "shop-grid");
    const side = el("div", undefined, "shop-side");
    const mapNode = el("div", undefined, "market-map");
    mapNode.setAttribute("aria-label", "Kitchens and drop-off");
    const info = el("p", "Tap the map for drop-off or use your location.");
    const basket = el("div", undefined, "basket");
    const catalogue = el("div");
    const count = el("p");
    count.setAttribute("role", "status");
    const cards = el("div", undefined, "kitchen-cards");
    catalogue.append(count, cards);
    side.append(mapNode, info, basket);
    grid.append(catalogue, side);
    root.append(title);
    const practice = kitchens.find((k) => k.id === practiceKitchenId);
    if (practice) {
      const instructions = el("div", undefined, "practice-kitchen");
      instructions.append(
        el(
          "p",
          "For a full delivery, order from " +
            practice.name +
            ". Sign in as Restaurant to prepare it and as Rider to deliver it.",
        ),
        button("Open my test kitchen", () => {
          const kitchen = kitchens.find((k) => k.id === practiceKitchenId);
          if (kitchen) choose(kitchen, true);
        }),
      );
      root.append(instructions);
    }
    root.append(toolbar, grid);
    const map = mapAt(mapNode),
      markers = L.layerGroup().addTo(map);
    const cart = new Map();
    let activeCity = city.value;
    let selected,
      pin,
      point,
      pending,
      busy = false;
    const message = el("p", undefined, "cart-message");
    message.setAttribute("role", "status");
    function selectPoint(p) {
      if (busy) return;
      point = L.latLng(p);
      pin?.remove();
      pin = L.marker(point, {
        draggable: true,
        title: "Drop-off",
        icon: L.divIcon({
          className: "drop-icon",
          html: "●",
          iconSize: [26, 26],
        }),
      })
        .addTo(map)
        .bindTooltip("Drop-off");
      pin.on("dragend", () => {
        selectPoint(pin.getLatLng());
        render(false);
      });
      info.textContent =
        "Drop-off · " +
        point.lat.toFixed(5) +
        ", " +
        point.lng.toFixed(5) +
        " · Drag to move";
      message.textContent = "";
      drawMenu();
    }
    map.on("click", (event) => {
      selectPoint(event.latlng);
      render(false);
    });
    function choose(k, clearSearch = false) {
      if (busy) return;
      if (
        selected !== k &&
        cart.size &&
        !confirm("Switch kitchens and clear this cart?")
      )
        return;
      if (selected !== k) cart.clear();
      selected = k;
      city.value = k.city;
      if (clearSearch) search.value = "";
      message.textContent = "";
      drawMenu();
      render();
      side.scrollTop = 0;
      if (innerWidth < 850)
        side.scrollIntoView({ block: "start", behavior: "smooth" });
    }
    function drawMenu() {
      basket.replaceChildren();
      if (!selected) return;
      const k = selected;
      basket.append(el("h3", k.name), el("p", k.area + " · " + k.city));
      if (!k.is_open) {
        basket.append(el("p", "Kitchen closed"));
        return;
      }
      let amount = 0;
      for (const d of k.menu) {
        const row = el("div", undefined, "dish-row"),
          qty = cart.get(d) || 0;
        const minus = button("−", () => {
          if (busy) return;
          if (qty === 1) cart.delete(d);
          else cart.set(d, qty - 1);
          drawMenu();
        });
        const plus = button(qty ? "+" : "Add", () => {
          if (busy) return;
          cart.set(d, qty + 1);
          drawMenu();
        });
        minus.setAttribute("aria-label", "Remove " + d.name);
        plus.setAttribute("aria-label", "Add " + d.name);
        const line = el("div", d.name);
        line.append(el("small", money(d.price)));
        row.append(line);
        if (qty) row.append(minus, el("b", qty));
        row.append(plus);
        basket.append(row);
        amount += qty * d.price;
      }
      if (!cart.size) return;
      const km = point ? map.distance(coords(k), point) / 1000 : null;
      const submit = button("Place order · " + money(amount), async () => {
        if (busy || !point) return;
        const body = {
          restaurant_id: k.id,
          items: [...cart].map(([dish, quantity]) => ({ ...dish, quantity })),
          delivery: { lat: point.lat, lng: point.lng },
        };
        const fingerprint = JSON.stringify(body);
        if (pending?.fingerprint !== fingerprint)
          pending = { fingerprint, key: crypto.randomUUID() };
        busy = true;
        try {
          const order = await api("orders", body, {
            "Idempotency-Key": pending.key,
          });
          pending = null;
          cart.clear();
          drawMenu();
          await refresh();
          notice.textContent =
            "Order #" +
            order.id.slice(0, 8) +
            " placed. Confirm test payment below.";
          document
            .getElementById("deliveries")
            .scrollIntoView({ block: "start" });
        } catch (e) {
          message.textContent = e.message;
        } finally {
          busy = false;
        }
      });
      submit.classList.add("primary");
      submit.disabled = km === null || km > 15;
      basket.append(
        el(
          "p",
          km === null
            ? "Select a drop-off on the map."
            : km.toFixed(1) + " km to drop-off · 15 km delivery area",
        ),
        submit,
        message,
      );
    }
    function changeCity(name) {
      // A native select has already changed by the time its event fires.
      // Restore the previous filter until the switch is confirmed.
      city.value = activeCity;
      if (busy) return;
      if (selected && name && selected.city !== name) {
        if (cart.size && !confirm("Clear your cart to change cities?")) return;
        selected = null;
        cart.clear();
        drawMenu();
      }
      city.value = name;
      render();
    }
    function drawMarkers(shown) {
      markers.clearLayers();
      const groups = new Map();
      for (const kitchen of shown) {
        if (!groups.has(kitchen.city)) groups.set(kitchen.city, []);
        groups.get(kitchen.city).push(coords(kitchen));
      }
      // At national scale the individual kitchen pins would overlap.
      if (groups.size > 1) {
        for (const [name, pins] of groups) {
          const label = name + " · " + pins.length;
          const marker = L.marker(L.latLngBounds(pins).getCenter(), {
            title: label,
            icon: L.divIcon({
              className: "city-icon",
              html: String(pins.length),
              iconSize: [36, 36],
            }),
          }).addTo(markers);
          marker.bindTooltip(el("b", label)).on("click", () => changeCity(name));
        }
        return true;
      }
      shown.forEach((k, i) => {
        const marker = L.marker(coords(k), {
          title: k.name,
          icon: L.divIcon({
            className: "kitchen-icon" + (k === selected ? " chosen" : ""),
            html: String(i + 1),
            iconSize: [30, 30],
          }),
        }).addTo(markers);
        marker.bindTooltip(el("b", k.name)).on("click", () => choose(k));
      });
      return false;
    }
    function render(fit = true) {
      activeCity = city.value;
      cards.replaceChildren();
      const query = search.value.trim().toLowerCase();
      const shown = kitchens.filter(
        (k) =>
          (!city.value || k.city === city.value) &&
          [k.name, k.area, k.city, ...k.menu.map((d) => d.name)].some((v) =>
            v.toLowerCase().includes(query),
          ),
      );
      if (point)
        shown.sort(
          (a, b) =>
            map.distance(coords(a), point) - map.distance(coords(b), point),
        );
      const grouped = drawMarkers(shown);
      if (!point) {
        info.textContent = grouped
          ? "Choose a city marker to see its kitchens, or use your location."
          : "Tap the map for drop-off or use your location.";
      }
      count.textContent =
        shown.length +
        " demo kitchen" +
        (shown.length === 1 ? "" : "s") +
        " · " +
        (point ? "Closest first" : "Select a kitchen");
      if (!shown.length)
        cards.append(el("p", "No matches. Try All cities or another dish."));
      shown.forEach((k, i) => {
        const number = i + 1;
        const card = button("", () => choose(k));
        card.className = "kitchen-card";
        card.setAttribute("aria-pressed", String(k === selected));
        const img = photo(k.photo);
        img.append(el("span", number));
        const desc = el("div");
        const hits = k.menu.filter((d) => d.name.toLowerCase().includes(query));
        const sample = hits.length ? hits : k.menu;
        desc.append(
          el("small", k.area + " · " + k.city),
          el("h3", k.name),
          el(
            "p",
            sample
              .slice(0, 2)
              .map((d) => d.name)
              .join(" · "),
          ),
          el(
            "strong",
            k.is_open
              ? "From " +
                  money(Math.min(...sample.map((d) => d.price))) +
                  (point
                    ? " · " +
                      (map.distance(coords(k), point) / 1000).toFixed(1) +
                      " km"
                    : "")
              : "Closed",
          ),
        );
        card.append(img, desc);
        cards.append(card);
      });
      const bounds = shown.length ? shown : kitchens;
      const pins = bounds.map(coords);
      if (point && bounds.some((k) => map.distance(coords(k), point) <= 15000))
        pins.push(point);
      if (fit && pins.length) map.fitBounds(pins, { padding: [30, 30], maxZoom: 14 });
    }
    city.onchange = () => changeCity(city.value);
    search.oninput = () => render();
    render();
    let refreshing = false;
    async function syncCatalog() {
      if (refreshing || busy || document.hidden) return;
      refreshing = true;
      try {
        const fresh = await api("market/kitchens");
        if (busy || JSON.stringify(fresh.kitchens) === JSON.stringify(kitchens))
          return;
        const next = fresh.kitchens.find((k) => k.id === selected?.id);
        if (
          selected &&
          cart.size &&
          JSON.stringify(next) !== JSON.stringify(selected)
        ) {
          cart.clear();
          notice.textContent =
            "Your kitchen updated its menu or pickup. Please review your dishes again.";
        }
        kitchens.splice(
          0,
          kitchens.length,
          ...fresh.kitchens.map((k) =>
            cart.size && k.id === selected?.id ? selected : k,
          ),
        );
        selected = kitchens.find((k) => k.id === selected?.id);
        updateCities();
        drawMenu();
        render();
      } finally {
        refreshing = false;
      }
    }
    catalogue.append(button("Refresh menus", syncCatalog));
    setInterval(
      () =>
        syncCatalog().catch(() => {
          notice.textContent = "Menus may be out of date. Retrying shortly.";
        }),
      20000,
    );
  }

  async function kitchen({ api, actions, button, notice, form }) {
    const k = (await api("market/kitchens")).kitchens[0];
    if (!k) return;
    const head = el("div", undefined, "kitchen-head");
    const desc = el("div");
    desc.append(el("small", k.area + " · " + k.city), el("h2", k.name));
    head.append(photo(k.photo), desc);
    const editor = el("details", undefined, "editor");
    const lines = el("div");
    const open = field("Open for orders", "", "checkbox");
    open.checked = k.is_open;
    const label = el("label", " Open for orders");
    label.prepend(open);
    function add(d) {
      const row = el("div", undefined, "menu-edit");
      const price = field("Price in rupees", d.price, "number");
      price.min = 1;
      row.append(
        field("Dish name", d.name),
        price,
        button("Remove", () => row.remove()),
      );
      lines.append(row);
    }
    k.menu.forEach(add);
    const save = button("Save menu", async () => {
      const menu = [...lines.children].map((row) => ({
        name: row.children[0].value,
        price: row.children[1].valueAsNumber,
      }));
      const result = await api("market/menu", {
        menu,
        is_open: open.checked,
        revision: k.revision,
      });
      k.revision = result.revision;
      notice.textContent = "Menu saved.";
      editor.open = false;
    });
    save.classList.add("primary");
    editor.append(
      el("summary", "Manage menu & availability"),
      label,
      lines,
      button("Add dish", () => add({ name: "", price: "" })),
      save,
    );
    const pickup = el("details", undefined, "editor");
    const node = el("div", undefined, "market-map");
    form.lat.value = k.lat;
    form.lng.value = k.lng;
    pickup.append(el("summary", "Edit pickup pin"), node, form);
    actions.append(head, editor, pickup);
    const map = mapAt(node).setView(coords(k), 15);
    const pin = L.marker(coords(k), {
      icon: L.divIcon({
        className: "kitchen-icon",
        html: "K",
        iconSize: [30, 30],
      }),
    }).addTo(map);
    pickup.ontoggle = () => map.invalidateSize();
    map.on("click", ({ latlng }) => {
      pin.setLatLng(latlng);
      form.lat.value = latlng.lat;
      form.lng.value = latlng.lng;
    });
    form.addEventListener("change", () => {
      if (form.checkValidity())
        pin.setLatLng([+form.lat.value, +form.lng.value]);
    });
  }
  return { browse, kitchen, el, money, mapAt };
})();
