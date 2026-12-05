// Shared UI pieces: toasts, confirm dialog, form fields, error text, and the
// connection/outbox status in the header.
Core.ui = (() => {
  const h = Core.h;

  function toast(message, kind) {
    const box = document.getElementById("core-toasts");
    const el = h("div", { class: "core-toast " + (kind || "info"), role: kind === "error" ? "alert" : "status" }, message);
    box.append(el);
    setTimeout(() => el.remove(), kind === "error" ? 7000 : 4000);
  }

  // A sentence a person can act on, for any error from Core.api.
  function errorMessage(err) {
    if (!(err instanceof Core.api.ApiError)) return String(err && err.message || err);
    if (err.kind === "timeout") return "The server took too long to answer. Try again.";
    if (err.kind === "network") return "You're offline, or the server can't be reached.";
    if (err.status === 429) return `Too many attempts. Try again in ${err.retryAfter || 60} seconds.`;
    if (err.status === 503) return "The server is starting up. Try again in a moment.";
    if (err.status === 426) return "This version is out of date. Update to continue.";
    return err.detail || `Request failed (${err.status}).`;
  }

  function errorBox(err) {
    return h("div", { class: "core-error", role: "alert" }, errorMessage(err));
  }

  let fieldCount = 0;
  // A labelled input. attrs go to the <input> (or <select>/<textarea> via attrs.tag).
  function field(label, attrs) {
    const id = "core-f" + (++fieldCount);
    const { tag, hint, ...rest } = attrs || {};
    const input = h(tag || "input", { id, name: rest.name, ...rest });
    return h("div", { class: "core-field" },
      h("label", { for: id }, label), input, hint ? h("small", { class: "core-muted" }, hint) : null);
  }

  // Run fn while the form's buttons are disabled; show any error inside the form.
  async function submitting(form, fn) {
    const buttons = form.querySelectorAll("button");
    const errorSlot = form.querySelector(".core-form-error") || form.appendChild(h("div", { class: "core-form-error" }));
    Core.clear(errorSlot);
    buttons.forEach((b) => { b.disabled = true; });
    try {
      return await fn();
    } catch (err) {
      errorSlot.append(errorBox(err));
      return undefined;
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  function values(form) {
    return Object.fromEntries(new FormData(form).entries());
  }

  // Promise<boolean>. Uses <dialog>, so focus and Escape behave natively.
  function confirm(message, { confirmLabel = "OK", danger = false } = {}) {
    return new Promise((resolve) => {
      const dialog = h("dialog", { class: "core-dialog" },
        h("form", { method: "dialog" },
          h("p", {}, message),
          h("div", { class: "core-actions" },
            h("button", { value: "cancel", class: "core-button secondary" }, "Cancel"),
            h("button", { value: "ok", class: "core-button" + (danger ? " danger" : "") }, confirmLabel))));
      dialog.addEventListener("close", () => { dialog.remove(); resolve(dialog.returnValue === "ok"); });
      document.body.append(dialog);
      dialog.showModal();
    });
  }

  function section(title, ...children) {
    return h("section", { class: "core-card" }, title ? h("h2", {}, title) : null, ...children);
  }

  // Header status: offline / unsynced changes.
  let pendingCount = 0;
  function renderStatus() {
    const el = document.getElementById("core-status");
    const online = navigator.onLine;
    const parts = [];
    if (!online) parts.push("Offline");
    if (pendingCount) parts.push(`${pendingCount} unsynced`);
    el.textContent = parts.join(" · ");
    el.className = online ? (pendingCount ? "pending" : "") : "offline";
    el.hidden = parts.length === 0;
  }

  function start() {
    window.addEventListener("online", renderStatus);
    window.addEventListener("offline", renderStatus);
    Core.on("outbox:changed", ({ pending }) => { pendingCount = pending; renderStatus(); });
    Core.on("outbox:refused", (entry) => toast(`A change was refused by the server: ${entry.item.label}`
      + (entry.detail ? ` (${entry.detail})` : ""), "error"));
    renderStatus();
  }

  return { toast, errorMessage, errorBox, field, submitting, values, confirm, section, start };
})();
