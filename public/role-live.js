// Normal customer and rider workspaces use the same APIs as the demo.
(() => {
  function riderGPS(api, id, label, onStop) {
    let running = false;
    let timer;
    let generation = 0;
    const acquisition = () =>
      new Promise((resolve, reject) =>
        navigator.geolocation.getCurrentPosition(resolve, reject, {
          enableHighAccuracy: true,
          maximumAge: 0,
          timeout: 8000,
        }),
      );
    function stop() {
      running = false;
      generation++;
      clearTimeout(timer);
      label.textContent = "Live GPS off.";
      onStop?.();
    }
    async function tick(version) {
      if (!running || version !== generation) return;
      if (document.hidden) {
        label.textContent = "GPS paused while this tab is hidden.";
      } else {
        try {
          const position = await acquisition();
          if (!running || version !== generation) return;
          const fix = await api("riders/" + id + "/location", {
            lat: position.coords.latitude,
            lng: position.coords.longitude,
          });
          if (version === generation)
            label.textContent = fix.updated
              ? "Live GPS sharing is on."
              : "The fix was not accepted.";
        } catch (error) {
          if (version !== generation) return;
          if (error.code === 1) {
            stop();
            label.textContent =
              "Location permission denied. You can still send a map position.";
            return;
          }
          label.textContent = "Location unavailable. Retrying in five seconds.";
        }
      }
      if (running && version === generation)
        timer = setTimeout(() => tick(version), 5000);
    }
    window.addEventListener("pagehide", stop);
    return {
      toggle() {
        if (running) stop();
        else {
          running = true;
          label.textContent = "Getting device location…";
          void tick(++generation);
        }
        return running;
      },
      stop,
    };
  }

  function customerTracking(panel, status, mapElement) {
    let stream;
    let map;
    let pins;
    function stop() {
      stream?.abort();
      stream = null;
      map?.remove();
      map = null;
      panel.hidden = true;
    }
    function show(order) {
      status.textContent =
        order.status.replaceAll("_", " ") +
        (order.dispatch_status
          ? " · " + order.dispatch_status.replaceAll("_", " ")
          : "") +
        (order.eta_seconds == null
          ? " · ETA unavailable"
          : " · ETA " + order.eta_seconds + " seconds");
      if (!map) {
        map = L.map(mapElement, { scrollWheelZoom: false });
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
          attribution:
            '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
        }).addTo(map);
        pins = L.layerGroup().addTo(map);
        map.fitBounds(
          [order.pickup, order.delivery].map((p) => [p.lat, p.lng]),
          { padding: [25, 25], maxZoom: 16 },
        );
      }
      pins.clearLayers();
      const list = [
        [order.pickup, "Pickup", "#d8940d"],
        [order.delivery, "Drop-off", "#157557"],
      ];
      if (order.rider_location)
        list.push([
          order.rider_location,
          order.rider_location.online ? "Rider" : "Last rider fix",
          "#d93820",
        ]);
      for (const [point, name, color] of list)
        L.circleMarker([point.lat, point.lng], {
          radius: 9,
          color,
          fillOpacity: 0.8,
        })
          .bindTooltip(name)
          .addTo(pins);
    }
    function pause(signal, ms) {
      return new Promise((resolve) => {
        function done() {
          clearTimeout(timer);
          signal.removeEventListener("abort", done);
          resolve();
        }
        const timer = setTimeout(done, ms);
        signal.addEventListener("abort", done, { once: true });
      });
    }
    async function track(id, signal) {
      let last = -1;
      while (!signal.aborted) {
        let reader;
        try {
          const response = await fetch("/api/orders/" + id + "/track", {
            signal,
            cache: "no-store",
            headers: { Authorization: await account.authorization() },
          });
          if (
            response.status === 401 ||
            response.status === 403 ||
            response.status === 404
          ) {
            status.textContent = "Tracking is unavailable for this account.";
            return;
          }
          if (!response.ok) throw Error("Stream unavailable");
          reader = response.body
            .pipeThrough(new TextDecoderStream())
            .getReader();
          let buffer = "";
          while (!signal.aborted) {
            const { value, done } = await reader.read();
            if (done || signal.aborted) break;
            const parts = (buffer + value).split("\n\n");
            buffer = parts.pop();
            for (const part of parts) {
              const data = part
                .split("\n")
                .find((row) => row.startsWith("data: "));
              if (!data) continue;
              const order = JSON.parse(data.slice(6));
              const event = order.timeline.at(-1)?.id ?? 0;
              if (order.id !== id || event < last) continue;
              last = event;
              show(order);
              if (["DELIVERED", "CANCELLED"].includes(order.status)) return;
            }
          }
        } catch (error) {
          if (signal.aborted) break;
          if (error.status === 401) {
            status.textContent = "Sign in again to continue tracking.";
            return;
          }
        } finally {
          if (reader) await reader.cancel().catch(() => {});
        }
        if (signal.aborted) break;
        status.textContent = "Reconnecting. ETA paused.";
        await pause(signal, 1200);
      }
    }
    window.addEventListener("pagehide", stop);
    return {
      open(id) {
        stop();
        stream = new AbortController();
        panel.hidden = false;
        status.textContent = "Connecting to live tracking…";
        void track(id, stream.signal);
      },
      stop,
    };
  }
  window.roleLive = { riderGPS, customerTracking };
})();
