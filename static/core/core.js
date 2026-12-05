// Core namespace and small helpers. Template-owned: change it in pwa-template.
//
// Global names: build.js defines CLIENT_BUILD and APP_INFO; this file defines
// Core (template code) and App (the app's code). Nothing else may be global.
const Core = {};
const App = {};

(() => {
  // Build a DOM element. Text children become text nodes (never HTML), so
  // user data can be passed in directly. attrs: class, id, dataset, on<event>,
  // and any other attribute (set with setAttribute).
  Core.h = function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") el.className = value;
      else if (key === "dataset") Object.assign(el.dataset, value);
      else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
      else if (value === true) el.setAttribute(key, "");
      else el.setAttribute(key, String(value));
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  };

  Core.clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

  const bus = new EventTarget();
  // Subscribe to an app event; returns a function that unsubscribes.
  Core.on = (name, fn) => {
    const listener = (e) => fn(e.detail);
    bus.addEventListener(name, listener);
    return () => bus.removeEventListener(name, listener);
  };
  Core.emit = (name, detail) => bus.dispatchEvent(new CustomEvent(name, { detail }));

  Core.uuid = () => (crypto.randomUUID ? crypto.randomUUID()
    : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
      (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16)));

  Core.formatTime = (seconds) => new Date(seconds * 1000).toLocaleString();

  // -1, 0 or 1 for "MAJOR.MINOR.PATCH" strings.
  Core.compareVersions = (a, b) => {
    const pa = String(a).split(".").map(Number);
    const pb = String(b).split(".").map(Number);
    for (let i = 0; i < 3; i++) {
      if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) < (pb[i] || 0) ? -1 : 1;
    }
    return 0;
  };
})();
