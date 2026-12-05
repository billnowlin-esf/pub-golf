// App.theme: how the app looks.
//
//   appearance  light, dark, or follow the phone ("system"). Kept on this device.
//               <html data-mode> always holds the one in use: "light" or "dark".
//   season      the festive theme. One setting for everybody: whoever changes it
//               changes it for all, and every open app fades over in 300 ms
//               (the server tells them through the live stream).
//               <html data-season> holds it; app/settings.py lists the values.
//
// Colours live in app.css and seasons.css. Events: theme:changed {appearance, mode, season}.
(() => {
  const { h } = Core;
  const { storage } = App.util;
  const root = document.documentElement;
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");

  const APPEARANCES = [
    { value: "system", label: "Auto", icon: "phone" },
    { value: "light", label: "Light", icon: "sun" },
    { value: "dark", label: "Dark", icon: "moon" },
  ];
  // bits: what drifts across the page. up: they rise instead of falling.
  const SEASONS = [
    { value: "none", label: "None", emoji: "⛳", bits: [] },
    { value: "christmas", label: "Christmas", emoji: "🎄", bits: ["❄", "❅", "❆", "❄"] },
    { value: "thanksgiving", label: "Thanksgiving", emoji: "🦃", bits: ["🍂", "🍁", "🍂"] },
    { value: "halloween", label: "Halloween", emoji: "🎃", bits: ["🦇", "👻", "🎃", "🦇"], up: true },
    { value: "stpatricks", label: "St. Patrick's Day", emoji: "☘️", bits: ["☘️", "🍀", "☘️"] },
  ];
  const known = (value) => SEASONS.some((s) => s.value === value);

  let appearance = storage.get("appearance", "system");
  if (!APPEARANCES.some((a) => a.value === appearance)) appearance = "system";
  let season = storage.get("season", "none");
  if (!known(season)) season = "none";
  let layer = null;

  const mode = () => (appearance === "system" ? (dark.matches ? "dark" : "light") : appearance);

  // The browser's own chrome (status bar, task switcher) takes the header's colour.
  function syncChrome() {
    const header = document.querySelector(".core-header");
    const meta = document.querySelector('meta[name="theme-color"]');
    if (header && meta) meta.setAttribute("content", getComputedStyle(header).backgroundColor);
  }

  // Emoji drifting behind the page's cards. Positions and speeds are random,
  // set from script because the CSP allows no inline style attributes.
  function decorate() {
    if (layer) { layer.remove(); layer = null; }
    const bits = SEASONS.find((s) => s.value === season);
    if (!bits || !bits.bits.length) return;
    layer = h("div", { class: "pg-season-layer" + (bits.up ? " pg-season-up" : ""), "aria-hidden": "true" });
    for (let i = 0; i < 14; i++) {
      const bit = h("span", { class: "pg-season-bit" }, bits.bits[i % bits.bits.length]);
      bit.style.setProperty("--x", `${Math.round(Math.random() * 96)}%`);
      bit.style.setProperty("--size", `${(0.9 + Math.random() * 1.1).toFixed(2)}rem`);
      bit.style.setProperty("--time", `${(11 + Math.random() * 12).toFixed(1)}s`);
      bit.style.setProperty("--delay", `${(-Math.random() * 20).toFixed(1)}s`);
      bit.style.setProperty("--sway", `${Math.round(-40 + Math.random() * 80)}px`);
      layer.append(bit);
    }
    document.body.append(layer);
  }

  function apply() {
    root.dataset.mode = mode();
    root.dataset.season = season;
    decorate();
    syncChrome();
  }

  // Run change() as a 300 ms cross-fade of the whole page.
  function fade(change) {
    if (still.matches || document.visibilityState !== "visible") { change(); return; }
    if (typeof document.startViewTransition === "function") {
      root.classList.add("pg-fading");
      const done = () => root.classList.remove("pg-fading");
      try {
        const transition = document.startViewTransition(change);
        transition.finished.then(done, done);
        transition.ready.catch(() => {});                 // skipped (tab hidden, another one started)
        transition.updateCallbackDone.catch(() => {});
        return;
      } catch (err) {
        done();
      }
    }
    // Older browsers: let every colour ease for 300 ms.
    root.classList.add("pg-fading-colors");
    void root.offsetWidth;
    change();
    // The header's colour is mid-fade right now: read it again for the status bar when it has settled.
    setTimeout(() => { root.classList.remove("pg-fading-colors"); syncChrome(); }, 350);
  }

  function announce() {
    Core.emit("theme:changed", { appearance, mode: mode(), season });
  }

  function setAppearance(next) {
    if (!APPEARANCES.some((a) => a.value === next) || next === appearance) return;
    appearance = next;
    storage.set("appearance", next);
    fade(apply);
    announce();
  }

  // Show a season here. Everyone else gets it from the server (saveSeason).
  function showSeason(next, { animate = true } = {}) {
    if (!known(next)) next = "none";
    if (next === season) return;
    season = next;
    storage.set("season", next);
    if (animate) fade(apply); else apply();
    announce();
  }

  // Change the season for everyone. Needs the network: there's no point
  // queueing a costume change for later.
  async function saveSeason(next) {
    const { data } = await Core.api.put("/api/settings/theme", { theme: next });
    showSeason(data.theme);
    return data.theme;
  }

  apply();
  dark.addEventListener("change", () => { if (appearance === "system") { fade(apply); announce(); } });
  Core.on("live:theme", ({ theme }) => showSeason(theme));
  // Signed-out visitors have no live stream; ask once so the sign-in screen is dressed too.
  Core.api.get("/api/settings/theme").then(({ data }) => showSeason(data.theme), () => {});

  App.theme = {
    APPEARANCES, SEASONS, setAppearance, saveSeason, showSeason,
    get appearance() { return appearance; },
    get mode() { return mode(); },
    get season() { return season; },
  };
})();
