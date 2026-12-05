// App.map: a Leaflet map of Chicago with numbered pins, a course route, a
// draggable location picker and a "you are here" dot. App-owned.
//
// Tiles come from this server (/api/map/tiles/..., an OpenStreetMap proxy),
// because the Content-Security-Policy only allows images from 'self'. Pins
// are L.divIcon elements styled in map.css (classes start with pg-map-).
// There are no Leaflet popups: screens show details from onPinClick.
(() => {
  const L = App.L;

  const CHICAGO = Object.freeze({
    center: Object.freeze([41.91, -87.65]),
    zoom: 12,
    bounds: Object.freeze([Object.freeze([41.55, -88.05]), Object.freeze([42.15, -87.40])]),
  });
  const MIN_ZOOM = 10;
  const MAX_ZOOM = 19;
  const MAX_TILE_ZOOM = 18;    // the server serves tiles up to here (app/maps.py); closer in, they are enlarged
  const SINGLE_POINT_ZOOM = 16;
  const FIT_MAX_ZOOM = 17;
  const TILE_URL = "/api/map/tiles/{z}/{x}/{y}.png";
  const ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright" rel="noopener" target="_blank">'
    + "OpenStreetMap</a> contributors";
  const PREFIX = '<a href="https://leafletjs.com" rel="noopener" target="_blank">Leaflet</a>';
  const KINDS = new Set(["hole", "bar", "done"]);
  const COARSE = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;

  // Great-circle distance in metres between two {lat, lng} points.
  function distanceMeters(a, b) {
    const R = 6371008.8;
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad;
    const dLng = (b.lng - a.lng) * rad;
    const s = Math.sin(dLat / 2) ** 2
      + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
  }

  // A link that opens walking directions in the phone's maps app (Google Maps
  // universal link: the app if installed, otherwise the website).
  function directionsUrl(place) {
    const params = new URLSearchParams({
      api: "1",
      destination: `${Number(place.lat).toFixed(6)},${Number(place.lng).toFixed(6)}`,
      travelmode: "walking",
    });
    return `https://www.google.com/maps/dir/?${params}`;
  }

  const toLatLng = (p) => L.latLng(Number(p.lat), Number(p.lng));
  const plain = (latlng) => ({ lat: latlng.lat, lng: latlng.lng });
  const validPoint = (p) => p && Number.isFinite(Number(p.lat)) && Number.isFinite(Number(p.lng));

  function pinIcon(pin) {
    const kind = KINDS.has(pin.kind) ? pin.kind : "hole";
    const label = pin.label === undefined || pin.label === null ? "" : String(pin.label);
    const classes = ["pg-map-pin", `pg-map-pin--${kind}`];
    if (pin.active) classes.push("is-active");
    if (label.length > 2) classes.push("pg-map-pin--long");
    const body = document.createElement("span");
    body.className = "pg-map-pin-body";
    const inner = document.createElement("span");
    if (label) {
      inner.className = "pg-map-pin-label";
      inner.textContent = label;
    } else {
      inner.className = "pg-map-pin-dot";
    }
    body.append(inner);
    return L.divIcon({ className: classes.join(" "), html: body, iconSize: [44, 44], iconAnchor: [22, 42] });
  }

  function pickerIcon() {
    const body = document.createElement("span");
    body.className = "pg-map-picker-body";
    return L.divIcon({ className: "pg-map-picker", html: body, iconSize: [44, 52], iconAnchor: [22, 50] });
  }

  function youIcon() {
    return L.divIcon({ className: "pg-map-you", html: "", iconSize: [22, 22], iconAnchor: [11, 11] });
  }

  function locationError(err) {
    switch (err && err.code) {
      case 1: return new Error("Location access is turned off for this site. Allow it in your browser settings to see where you are.");
      case 2: return new Error("Your location couldn't be found right now.");
      case 3: return new Error("Finding your location took too long. Try again.");
      default: return new Error("Your location isn't available.");
    }
  }

  function create(container, options = {}) {
    const interactive = options.interactive !== false;
    const center = validPoint(options.center) ? toLatLng(options.center) : L.latLng(CHICAGO.center);
    const zoom = Number.isFinite(options.zoom) ? options.zoom : CHICAGO.zoom;
    const bounds = L.latLngBounds(CHICAGO.bounds);

    container.classList.add("pg-map");
    container.classList.toggle("pg-map--static", !interactive);

    const map = L.map(container, {
      center,
      zoom,
      minZoom: MIN_ZOOM,
      maxZoom: MAX_ZOOM,
      maxBounds: bounds.pad(0.05),
      maxBoundsViscosity: 0.8,
      zoomControl: interactive && !COARSE,   // phones pinch; the buttons would only cover pins
      attributionControl: true,
      dragging: interactive,
      touchZoom: interactive,
      doubleClickZoom: interactive,
      scrollWheelZoom: interactive,
      boxZoom: interactive,
      keyboard: interactive,
      closePopupOnClick: false,
    });
    map.attributionControl.setPrefix(PREFIX);
    const tiles = L.tileLayer(TILE_URL, {
      minZoom: MIN_ZOOM,
      maxZoom: MAX_ZOOM,
      maxNativeZoom: MAX_TILE_ZOOM,
      bounds,                 // never ask for tiles the server refuses
      attribution: ATTRIBUTION,
      className: "pg-map-tiles",
    }).addTo(map);
    // The server answers "busy" rather than queue when many tiles are wanted
    // at once. Ask once more a moment later, so the map doesn't keep a hole.
    tiles.on("tileerror", (event) => {
      const tile = event.tile;
      if (!tile || tile.dataset.pgRetried) return;
      tile.dataset.pgRetried = "yes";
      const src = tile.src;
      setTimeout(() => { if (tile.isConnected) tile.src = src; }, 1500);
    });

    const routeLayer = L.layerGroup().addTo(map);
    const pinLayer = L.layerGroup().addTo(map);
    const pinClickFns = new Set();
    const mapClickFns = new Set();
    let pins = [];
    let picker = null;
    let you = null;
    let destroyed = false;
    let pendingFit = false;

    map.on("click", (e) => { for (const fn of mapClickFns) fn(plain(e.latlng)); });

    const hasSize = () => container.clientWidth > 0 && container.clientHeight > 0;

    function doFit() {
      const points = pins.map((p) => toLatLng(p));
      if (picker) points.push(picker.getLatLng());
      if (points.length === 0) {
        map.setView(CHICAGO.center, CHICAGO.zoom);
      } else if (points.length === 1) {
        map.setView(points[0], Math.max(map.getZoom(), SINGLE_POINT_ZOOM));
      } else {
        // Room for a pin's height above its point, for the zoom buttons (top left,
        // where shown) and for a screen's own button in the bottom right corner.
        map.fitBounds(L.latLngBounds(points), {
          paddingTopLeft: [COARSE ? 32 : 72, 56], paddingBottomRight: [72, 24], maxZoom: FIT_MAX_ZOOM,
        });
      }
    }

    // Fitting a hidden (zero-sized) map gives nonsense, so wait until it has a size.
    function fit() {
      if (destroyed) return;
      if (!hasSize()) { pendingFit = true; return; }
      pendingFit = false;
      doFit();
    }

    function invalidate() {
      if (destroyed) return;
      map.invalidateSize({ pan: false });
      if (pendingFit && hasSize()) fit();
    }

    // Keep Leaflet in step when the container is shown, hidden or resized
    // (bottom sheets, tabs, rotation). invalidate() is still there for callers.
    let resizeObserver = null;
    if (typeof ResizeObserver === "function") {
      let frame = 0;
      resizeObserver = new ResizeObserver(() => {
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(invalidate);
      });
      resizeObserver.observe(container);
    }

    function setPins(list, { fit: fitAfter = false } = {}) {
      if (destroyed) return;
      pinLayer.clearLayers();
      pins = (list || []).filter(validPoint).map((p) => ({ ...p }));
      for (const pin of pins) {
        const name = pin.title || (pin.label !== undefined && pin.label !== null ? String(pin.label) : "");
        const marker = L.marker(toLatLng(pin), {
          icon: pinIcon(pin),
          title: pin.title || "",
          keyboard: true,
          riseOnHover: true,
          zIndexOffset: pin.active ? 1000 : 0,
        });
        marker.on("click", () => { for (const fn of pinClickFns) fn(pin); });
        marker.addTo(pinLayer);
        const el = marker.getElement();
        if (el) {
          if (name) el.setAttribute("aria-label", name);
          if (pin.id !== undefined && pin.id !== null) el.dataset.pinId = String(pin.id);
        }
      }
      if (fitAfter) fit();
    }

    function setRoute(points) {
      if (destroyed) return;
      routeLayer.clearLayers();
      const latlngs = (points || []).filter(validPoint).map(toLatLng);
      if (latlngs.length < 2) return;
      L.polyline(latlngs, { className: "pg-map-route-casing", interactive: false }).addTo(routeLayer);
      L.polyline(latlngs, { className: "pg-map-route", interactive: false }).addTo(routeLayer);
    }

    function setPicker(point, { draggable = true, onMove } = {}) {
      if (destroyed) return;
      if (picker) { picker.remove(); picker = null; }
      if (!validPoint(point)) return;
      picker = L.marker(toLatLng(point), {
        icon: pickerIcon(),
        draggable,
        autoPan: true,
        keyboard: false,
        zIndexOffset: 2000,
        title: "Chosen location",
      }).addTo(map);
      const el = picker.getElement();
      if (el) el.setAttribute("aria-label", draggable ? "Chosen location (drag to move)" : "Chosen location");
      picker.on("dragend", () => {
        if (typeof onMove === "function") onMove(plain(picker.getLatLng()));
      });
    }

    function setView(point, zoomLevel) {
      if (destroyed || !validPoint(point)) return;
      map.setView(toLatLng(point), Number.isFinite(zoomLevel) ? zoomLevel : map.getZoom());
    }

    function locate() {
      return new Promise((resolve, reject) => {
        if (!("geolocation" in navigator)) {
          reject(new Error("Location isn't available on this device."));
          return;
        }
        navigator.geolocation.getCurrentPosition((pos) => {
          const here = { lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy };
          if (!destroyed) {
            if (you) you.remove();
            you = L.layerGroup([
              L.circle([here.lat, here.lng], {
                radius: Math.min(Math.max(here.accuracy || 0, 5), 2000),
                className: "pg-map-accuracy",
                interactive: false,
              }),
              L.marker([here.lat, here.lng], {
                icon: youIcon(), interactive: false, keyboard: false, zIndexOffset: 1500,
              }),
            ]).addTo(map);
          }
          resolve(here);
        }, (err) => reject(locationError(err)), { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
      });
    }

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      if (resizeObserver) resizeObserver.disconnect();
      pinClickFns.clear();
      mapClickFns.clear();
      map.remove();
      container.classList.remove("pg-map", "pg-map--static");
    }

    return {
      map,                                   // the Leaflet map, for anything not covered here
      setPins,
      setRoute,
      onPinClick(fn) { pinClickFns.add(fn); return () => pinClickFns.delete(fn); },
      onMapClick(fn) { mapClickFns.add(fn); return () => mapClickFns.delete(fn); },
      setPicker,
      setView,
      fit,
      locate,
      invalidate,
      destroy,
    };
  }

  App.map = { CHICAGO, distanceMeters, directionsUrl, create };
})();
