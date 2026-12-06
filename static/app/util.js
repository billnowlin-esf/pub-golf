// App.util: small pieces every screen uses. Icons, bottom sheets, formatting,
// sharing, and the bits of page chrome the app adds around the core shell
// (the settings link in the header, which bottom tab is lit).
(() => {
  const { h } = Core;
  const SVG = "http://www.w3.org/2000/svg";

  // --- icons ------------------------------------------------------------------
  // 24x24 line icons drawn for this app. Each is one path, stroked with currentColor.
  const ICONS = {
    plus: "M12 5v14M5 12h14",
    receipt: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
    minus: "M5 12h14",
    check: "M5 13l4 4L19 7",
    x: "M6 6l12 12M18 6L6 18",
    left: "M15 5l-7 7 7 7",
    right: "M9 5l7 7-7 7",
    up: "M5 15l7-7 7 7",
    down: "M5 9l7 7 7-7",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    flag: "M6 21V4M6 4h11l-2.5 4L17 12H6",
    pin: "M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21zM12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
    trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    edit: "M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4",
    share: "M12 15V3M8 7l4-4 4 4M5 12v8h14v-8",
    trophy: "M8 4h8v5a4 4 0 0 1-8 0V4zM8 6H4v1a4 4 0 0 0 4 4M16 6h4v1a4 4 0 0 1-4 4M12 13v4M8 20h8",
    users: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.3a3.5 3.5 0 0 1 0 6.4M18 14.2a6.5 6.5 0 0 1 3.5 5.8",
    person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
    sliders: "M4 6h9M19 6h1M4 12h3M13 12h7M4 18h11M16 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM10 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
    beer: "M6 8h10v11a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8zM16 10h2a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-2M6 8a3 3 0 0 1 3-4 3.5 3.5 0 0 1 6 0 2.5 2.5 0 0 1 1 4M10 12v5M13 12v5",
    map: "M9 4L3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14",
    drop: "M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.500 6-11 6-11z",
    shot: "M7 4h10l-1.500 16h-7L7 4zM7.600 10h8.800",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
    link: "M10 14a4 4 0 0 0 5.700 0l3-3a4 4 0 0 0-5.700-5.700l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3a4 4 0 0 0 5.700 5.700l1-1",
    note: "M5 4h14v12l-4 4H5V4zM15 20v-4h4M8 9h8M8 13h5",
    locate: "M12 3v3M12 18v3M3 12h3M18 12h3M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10z",
    copy: "M9 9h11v11H9zM5 15H4V4h11v1",
    sun: "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 2v2M12 20v2M2 12h2M20 12h2M4.900 4.900l1.400 1.400M17.700 17.700l1.400 1.400M4.900 19.100l1.400-1.400M17.700 6.300l1.400-1.400",
    moon: "M20 14.500A8 8 0 0 1 9.500 4 8 8 0 1 0 20 14.500z",
    phone: "M7 3h10v18H7zM11 18h2",
    shield: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6l8-3z",
    qr: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM19 14h1M14 19h2M19 18v2",
    search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
    list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01",
    external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
    walk: "M13 5a1.500 1.500 0 1 0 0-3 1.500 1.500 0 0 0 0 3zM10 21l2-6-3-3 1-5 4 3 3 1M8 12l1-4M13 15l3 6",
    cloudOff: "M3 3l18 18M7 7a5 5 0 0 0-1 9.900h10M10 5.300A6 6 0 0 1 18 10a4 4 0 0 1 2.600 6.500",
    play: "M7 4l13 8-13 8V4z",
    undo: "M4 9h10a6 6 0 0 1 0 12H8M4 9l4-4M4 9l4 4",
    sparkle: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6z",
  };

  function icon(name, attrs = {}) {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "pg-icon" + (attrs.class ? " " + attrs.class : ""));
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", ICONS[name] || ICONS.more);
    svg.append(path);
    return svg;
  }

  // A button with an optional icon. kind: "primary" | "soft" | "ghost" | "danger".
  function button(label, { icon: iconName, kind = "soft", onclick, type = "button", small, block, ...rest } = {}) {
    const cls = ["pg-btn", "pg-btn-" + kind, small ? "pg-btn-sm" : "", block ? "pg-btn-block" : ""].filter(Boolean).join(" ");
    return h("button", { type, class: cls, onclick, ...rest }, iconName ? icon(iconName) : null, label ? h("span", {}, label) : null);
  }

  function iconButton(iconName, label, { onclick, kind = "", ...rest } = {}) {
    return h("button", { type: "button", class: "pg-icon-btn " + kind, "aria-label": label, title: label, onclick, ...rest },
      icon(iconName));
  }

  // --- bottom sheets ------------------------------------------------------------
  // A <dialog> that slides up from the bottom. The phone's back button (or
  // gesture) closes it instead of leaving the screen: opening pushes a history
  // entry with the same address, so the hash router doesn't notice.
  //
  // A dialog reports "close" a moment after it closes. Code that closes one
  // sheet and at once opens another, or moves to another screen, would run
  // before the closed sheet has stepped back in the history, and leave a dead
  // entry that Back has to step over. So open sheets are tracked here, and a
  // new sheet (or go(), below) takes over the entry of a sheet that just closed.
  let sheetCount = 0;
  const openSheets = new Set();
  const staleEntry = () => !!(history.state && history.state.pgSheet && !openSheets.has(history.state.pgSheet));

  // Move to another screen. Use this rather than Core.router.go right after closing a sheet.
  function go(path) {
    if (staleEntry()) location.replace("#" + path);
    else Core.router.go(path);
  }

  function sheet({ title, render, onClose, className }) {
    const token = ++sheetCount;
    let historyEntry = false;
    const dialog = h("dialog", { class: "pg-sheet" + (className ? " " + className : ""), "aria-label": title });
    const close = () => { openSheets.delete(token); if (dialog.open) dialog.close(); };
    const body = h("div", { class: "pg-sheet-body" });
    dialog.append(
      h("div", { class: "pg-sheet-head" },
        h("h2", {}, title),
        iconButton("x", "Close", { onclick: close })),
      body);
    // A click on the dialog element itself is a click on the backdrop.
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) { close(); return; }
      // A link to another screen: go there in place of the sheet's history entry.
      const link = e.target instanceof Element ? e.target.closest("a[href^='#/']") : null;
      if (link && !link.target) { e.preventDefault(); close(); go(link.getAttribute("href").slice(1)); }
    });
    // Back closes the top sheet only: when a sheet opened from this one closes, the
    // history lands on our own entry again, and that's no reason to close.
    const onPop = () => {
      if (history.state && history.state.pgSheet === token) return;
      historyEntry = false;
      close();
    };
    const onRoute = () => { historyEntry = false; close(); };
    dialog.addEventListener("close", () => {
      openSheets.delete(token);     // closed with Escape: close() above never ran
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("hashchange", onRoute);
      dialog.remove();
      if (historyEntry && history.state && history.state.pgSheet === token) history.back();
      if (typeof onClose === "function") onClose();
    });
    document.body.append(dialog);
    dialog.showModal();
    try {
      if (staleEntry()) history.replaceState({ pgSheet: token }, "");
      else history.pushState({ pgSheet: token }, "");
      historyEntry = true;
      window.addEventListener("popstate", onPop);
    } catch (err) { /* history unavailable: the close button still works */ }
    openSheets.add(token);
    window.addEventListener("hashchange", onRoute);
    try {
      render(body, close);
    } catch (err) {
      close();      // never leave an empty sheet open
      console.info("sheet failed to render", err);
      Core.ui.toast("That couldn't be opened. Try again.", "error");
    }
    return { close, body, dialog };
  }

  // A sheet of choices. items: [{ label, icon, danger, hint, onclick }].
  function menu(title, items) {
    return sheet({
      title,
      className: "pg-sheet-menu",
      render(body, close) {
        body.append(h("div", { class: "pg-menu" }, items.filter(Boolean).map((item) =>
          h("button", { type: "button", class: "pg-menu-item" + (item.danger ? " danger" : ""),
            onclick: () => { close(); item.onclick(); } },
          item.icon ? icon(item.icon) : null,
          h("span", { class: "pg-menu-text" }, h("strong", {}, item.label), item.hint ? h("small", {}, item.hint) : null)))));
      },
    });
  }

  // --- formatting ----------------------------------------------------------------
  const MINUS = "−";

  // Score against par, golf style: E, +3, −2.
  function toPar(n) {
    if (!n) return "E";
    return n > 0 ? "+" + n : MINUS + Math.abs(n);
  }

  // Cents as dollars: 4250 -> "$42.50", 4200 -> "$42".
  function money(cents) {
    if (typeof cents !== "number") return "";
    const rest = cents % 100;
    return "$" + Math.floor(cents / 100).toLocaleString("en-US") + (rest ? "." + String(rest).padStart(2, "0") : "");
  }

  // What someone typed as an amount -> cents. null when empty, NaN when it isn't an amount.
  function parseMoney(text) {
    const clean = String(text || "").replace(/[$\s]/g, "").replace(/,(\d{3})(?!\d)/g, "$1");
    if (!clean) return null;
    const parts = /^(\d{1,6})(?:[.,](\d{1,2}))?$/.exec(clean);
    if (!parts) return NaN;
    return Number(parts[1]) * 100 + (parts[2] ? Number(parts[2].padEnd(2, "0")) : 0);
  }

  // A signed stroke count for penalties and rewards: +4, −2.
  function signed(n) {
    return n >= 0 ? "+" + n : MINUS + Math.abs(n);
  }

  // What golfers call a score on one hole.
  function scoreName(strokes, par) {
    if (strokes === null || strokes === undefined) return "";
    const diff = strokes - par;
    if (strokes === 1 && par > 1) return "Downed in one";
    if (diff <= -3) return "Albatross";
    if (diff === -2) return "Eagle";
    if (diff === -1) return "Birdie";
    if (diff === 0) return "Par";
    if (diff === 1) return "Bogey";
    if (diff === 2) return "Double bogey";
    if (diff === 3) return "Triple bogey";
    return "+" + diff;
  }

  // Which way a score leans, for colour: "under" | "par" | "over" | "far".
  function scoreTone(strokes, par) {
    if (strokes === null || strokes === undefined) return "none";
    const diff = strokes - par;
    if (diff < 0) return "under";
    if (diff === 0) return "par";
    return diff >= 3 ? "far" : "over";
  }

  function ordinal(n) {
    const s = ["th", "st", "nd", "rd"];
    const v = n % 100;
    return n + (s[(v - 20) % 10] || s[v] || s[0]);
  }

  function plural(n, one, many) {
    return `${n} ${n === 1 ? one : (many || one + "s")}`;
  }

  // "2026-12-12" -> "Sat, Dec 12" (the year is added when it isn't this one).
  function formatDay(isoDate) {
    if (!isoDate) return "";
    const [y, m, d] = isoDate.split("-").map(Number);
    const date = new Date(y, m - 1, d);
    if (Number.isNaN(date.getTime())) return isoDate;
    const opts = { weekday: "short", month: "short", day: "numeric" };
    if (y !== new Date().getFullYear()) opts.year = "numeric";
    return date.toLocaleDateString(undefined, opts);
  }

  function today() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  }

  // Seconds since the epoch -> "just now", "5 min ago", "Tue 9:14 PM", "Dec 3".
  function ago(seconds) {
    if (!seconds) return "";
    const diff = Date.now() / 1000 - seconds;
    if (diff < 45) return "just now";
    if (diff < 3600) return `${Math.max(1, Math.round(diff / 60))} min ago`;
    const date = new Date(seconds * 1000);
    const time = date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    if (diff < 20 * 3600) return time;
    if (diff < 6 * 86400) return `${date.toLocaleDateString(undefined, { weekday: "short" })} ${time}`;
    return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  function distance(meters) {
    const miles = meters / 1609.344;
    if (miles < 0.1) return `${Math.max(10, Math.round(meters * 3.28084 / 10) * 10)} ft`;
    return `${miles.toFixed(miles < 10 ? 1 : 0)} mi`;
  }

  function walkMinutes(meters) {
    return Math.max(1, Math.round(meters / 80));  // about 3 mph
  }

  function initials(name) {
    const words = String(name || "?").trim().split(/\s+/).filter(Boolean);
    const letters = words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] || "?").slice(0, 2);
    return letters.toUpperCase();
  }

  // A round badge with a player's initials. The colour is picked from the name
  // (one of twelve classes in app.css), so a player looks the same everywhere.
  function avatar(name, extraClass) {
    let hash = 0;
    for (const ch of String(name || "")) hash = (hash * 31 + ch.codePointAt(0)) % 9973;
    return h("span", { class: `pg-avatar pg-hue-${hash % 12}${extraClass ? " " + extraClass : ""}`, "aria-hidden": "true" },
      initials(name));
  }

  // Give el new children in one step. Clearing it first and appending after
  // leaves the page empty for a moment, and a phone that lays the page out in
  // that moment loses its place (it jumps to the top).
  function fill(el, ...children) {
    el.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
    return el;
  }

  function debounce(fn, ms) {
    let timer = null;
    const run = (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
    run.cancel = () => clearTimeout(timer);
    return run;
  }

  // localStorage that never throws (private windows, storage turned off).
  // Redrawing a list throws its buttons away, and the keyboard or screen-reader
  // focus with them. Call this before the redraw and the function it returns
  // after: focus goes back to the control with the same data-focus (or
  // aria-label) as the one that had it.
  function holdFocus(root) {
    const el = document.activeElement;
    if (!el || el === document.body || !root.contains(el)) return () => {};
    const keyOf = (node) => node.getAttribute("data-focus") || node.getAttribute("aria-label");
    const key = keyOf(el);
    const tag = el.tagName;
    if (!key) return () => {};
    return () => {
      if (root.contains(document.activeElement)) return;
      const next = [...root.querySelectorAll(tag)].find((node) => keyOf(node) === key && !node.disabled);
      if (next) next.focus({ preventScroll: true });
    };
  }

  const storage = {
    get(key, fallback = null) {
      try { const v = localStorage.getItem("pubgolf." + key); return v === null ? fallback : v; } catch (e) { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem("pubgolf." + key, value); } catch (e) { /* not saved; fine */ }
    },
    remove(key) {
      try { localStorage.removeItem("pubgolf." + key); } catch (e) { /* nothing to remove */ }
    },
  };

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {
      return false;
    }
  }

  // The phone's share sheet when there is one, else copy to the clipboard.
  async function share({ title, text, url }) {
    if (navigator.share) {
      try {
        await navigator.share({ title, text, url });
        return;
      } catch (err) {
        if (err && err.name === "AbortError") return;  // the user closed the share sheet
      }
    }
    if (await copyText(url || text)) Core.ui.toast("Copied to the clipboard.");
    else Core.ui.toast("Couldn't copy that on this device.", "error");
  }

  function vibrate(ms = 8) {
    try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) { /* not supported */ }
  }

  // --- small building blocks -----------------------------------------------------
  function empty(iconName, title, text, action) {
    return h("div", { class: "pg-empty" }, h("div", { class: "pg-empty-icon" }, icon(iconName)),
      h("h2", {}, title), text ? h("p", {}, text) : null, action || null);
  }

  // A note under the header of a screen: offline copy, unsynced changes, errors.
  function notice(text, kind = "info", iconName) {
    return h("p", { class: "pg-notice pg-notice-" + kind, role: "status" },
      icon(iconName || (kind === "warn" ? "cloudOff" : "note")), h("span", {}, text));
  }

  // [−] 3 [+] for small whole numbers. onChange(value) after each tap.
  function stepper({ value, min = 0, max = 99, label, onChange, format }) {
    let current = value;
    const out = h("output", { class: "pg-stepper-value", "aria-live": "polite" });
    const less = iconButton("minus", `Lower ${label}`, { kind: "pg-stepper-btn" });
    const more = iconButton("plus", `Raise ${label}`, { kind: "pg-stepper-btn" });
    const draw = () => {
      out.textContent = format ? format(current) : String(current);
      less.disabled = current <= min;
      more.disabled = current >= max;
    };
    const set = (next) => {
      current = Math.min(max, Math.max(min, next));
      draw();
      vibrate();
      onChange(current);
    };
    less.addEventListener("click", () => set(current - 1));
    more.addEventListener("click", () => set(current + 1));
    draw();
    const el = h("div", { class: "pg-stepper", role: "group", "aria-label": label }, less, out, more);
    el.setValue = (v) => { current = v; draw(); };
    return el;
  }

  // One choice out of a few, as a row of pills. options: [{ value, label, icon }].
  function segmented({ options, value, label, onChange, className }) {
    const group = h("div", { class: "pg-seg" + (className ? " " + className : ""), role: "tablist", "aria-label": label });
    const select = (v) => {
      for (const b of group.children) {
        const on = b.dataset.value === String(v);
        b.classList.toggle("on", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      }
    };
    for (const opt of options) {
      group.append(h("button", { type: "button", role: "tab", dataset: { value: String(opt.value) },
        onclick: () => { select(opt.value); onChange(opt.value); } },
      opt.icon ? icon(opt.icon) : null, h("span", {}, opt.label)));
    }
    select(value);
    group.select = select;
    return group;
  }

  // Run fn now and whenever any of the named Core events fires; one run at a
  // time, with one more queued if events arrive meanwhile. Returns a stop function.
  function onEvents(names, fn) {
    let running = false;
    let again = false;
    let stopped = false;
    const run = async () => {
      if (stopped) return;
      if (running) { again = true; return; }
      running = true;
      try {
        do { again = false; await fn(); } while (again && !stopped);
      } catch (err) {
        console.info("redraw failed", err);
      } finally {
        running = false;
      }
    };
    const offs = names.map((name) => Core.on(name, run));
    return { run, stop: () => { stopped = true; offs.forEach((off) => off()); } };
  }

  // --- page chrome ----------------------------------------------------------------
  // Which bottom tab a path belongs to. app.css lights the tab from <html data-section>.
  function sectionFor(path) {
    if (path === "/" || path.startsWith("/games")) return "games";
    const first = path.split("/")[1] || "";
    return ["bars", "crew", "settings", "account", "admin"].includes(first) ? first : "";
  }

  function syncSection() {
    const path = Core.router.current();
    const root = document.documentElement;
    root.dataset.section = sectionFor(path);
    root.dataset.signedIn = Core.session.user ? "yes" : "no";
  }

  function addSettingsLink() {
    const header = document.querySelector(".core-header");
    if (!header || header.querySelector(".pg-settings-link")) return;
    header.append(h("a", { class: "pg-settings-link", href: "#/settings", "aria-label": "Settings", title: "Settings" },
      icon("sliders")));
  }

  function start() {
    addSettingsLink();
    syncSection();
    window.addEventListener("hashchange", syncSection);
    Core.on("auth:changed", syncSection);
    Core.on("app:ready", syncSection);
  }

  App.util = {
    icon, button, iconButton, sheet, menu, toPar, signed, scoreName, scoreTone, ordinal, plural, formatDay, today, ago,
    distance, walkMinutes, initials, avatar, debounce, storage, copyText, share, vibrate, empty, notice, stepper,
    segmented, onEvents, sectionFor, go, holdFocus, fill, money, parseMoney, MINUS,
  };
  start();
})();
