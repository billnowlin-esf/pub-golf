// Service worker registration and app updates.
//
//   * A new deploy changes /sw.js (its cache name holds a content hash). The
//     browser installs the new worker next to the old one; a banner offers
//     "Reload", which activates it.
//   * Every API response carries X-Min-Client-Build. If CLIENT_BUILD is older,
//     a blocking screen covers the app and updates it. The outbox pauses (the
//     server refuses writes from outdated clients with 426), so queued changes
//     are kept and sent by the new version.
Core.update = (() => {
  const update = { required: false, minBuild: null, registration: null, waiting: null };
  let applying = false;

  function supported() {
    return "serviceWorker" in navigator && location.protocol !== "file:";
  }

  function showBanner() {
    const banner = Core.clear(document.getElementById("core-banner"));
    banner.append(
      Core.h("span", {}, "A new version is ready."),
      Core.h("button", { type: "button", class: "core-button small", onclick: apply }, "Reload"),
    );
    banner.hidden = false;
  }

  function onWaiting(worker) {
    update.waiting = worker;
    Core.emit("update:ready");
    if (update.required) apply();
    else showBanner();
  }

  // Activate the waiting worker (the page reloads on controllerchange), or
  // just reload when there is none.
  function apply() {
    if (update.waiting) {
      applying = true;
      update.waiting.postMessage({ type: "SKIP_WAITING" });
    } else {
      location.reload();
    }
  }

  // Last resort for the blocking screen: drop the service worker and its
  // caches, then reload from the network. IndexedDB (the outbox) is kept.
  async function resetFiles() {
    if (supported()) {
      for (const reg of await navigator.serviceWorker.getRegistrations()) await reg.unregister();
    }
    if (window.caches) for (const name of await caches.keys()) await caches.delete(name);
    location.reload();
  }

  async function check() {
    if (!update.registration) return;
    try { await update.registration.update(); } catch (err) { /* offline: try again later */ }
  }

  function showBlocker() {
    const blocker = Core.clear(document.getElementById("core-blocker"));
    const status = Core.h("p", { class: "core-muted", id: "core-blocker-status", role: "status" }, "Checking for the new version…");
    blocker.append(Core.h("div", { class: "core-blocker-card", role: "alertdialog", "aria-modal": "true",
      "aria-labelledby": "core-blocker-title" },
      Core.h("h2", { id: "core-blocker-title" }, "Update required"),
      Core.h("p", {}, `This copy of ${APP_INFO.name} (version ${CLIENT_BUILD}) is older than the server accepts `
        + `(${update.minBuild} or newer). Changes you haven't synced yet are kept and will be sent after the update.`),
      status,
      Core.h("div", { class: "core-actions" },
        Core.h("button", { type: "button", class: "core-button", onclick: async () => {
          status.textContent = "Updating…";
          await check();
          if (update.waiting) apply();
          else if (!supported()) location.reload();
          else status.textContent = "No new version found yet. Check your connection and try again.";
        } }, "Update now"),
        Core.h("button", { type: "button", class: "core-button secondary", onclick: resetFiles }, "Reset app files")),
    ));
    blocker.hidden = false;
    document.body.classList.add("core-blocked");
    blocker.querySelector("button").focus();
  }

  update.checkMin = function checkMin(min) {
    if (update.required || Core.compareVersions(CLIENT_BUILD, min) >= 0) return;
    update.required = true;
    update.minBuild = min;
    showBlocker();
    Core.emit("update:required", { min });
    if (update.waiting) apply();
    else check();
  };

  update.start = async function start() {
    if (!supported()) return;
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      // First install: the worker just claimed this page; nothing to reload.
      if (!hadController && !applying) return;
      if (applying) location.reload();
      else showBanner(); // another tab activated the new version
    });
    try {
      const reg = await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
      if (!reg) return; // registration blocked (some embedded browsers and test harnesses)
      update.registration = reg;
      if (reg.waiting && navigator.serviceWorker.controller) onWaiting(reg.waiting);
      reg.addEventListener("updatefound", () => {
        const worker = reg.installing;
        if (!worker) return;
        worker.addEventListener("statechange", () => {
          if (worker.state === "installed" && navigator.serviceWorker.controller) onWaiting(worker);
        });
      });
    } catch (err) {
      console.error("service worker registration failed", err);
      return;
    }
    setInterval(check, 30 * 60 * 1000);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") check(); });
  };

  update.apply = apply;
  update.check = check;
  return update;
})();
