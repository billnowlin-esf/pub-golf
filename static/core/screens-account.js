// Account: profile, unsynced and refused changes, password, sessions,
// deletion, and version information.
(() => {
  const { h, ui } = Core;

  function profile(user) {
    const role = user.is_owner ? "Owner (admin)" : user.is_admin ? "Admin" : "Member";
    return ui.section("Your account",
      h("dl", { class: "core-dl" },
        h("dt", {}, "Username"), h("dd", {}, user.username),
        h("dt", {}, "Display name"), h("dd", {}, user.display_name || "—"),
        h("dt", {}, "Role"), h("dd", {}, role)),
      h("div", { class: "core-actions" },
        h("button", { type: "button", class: "core-button secondary", onclick: signOut }, "Sign out")));
  }

  async function signOut() {
    const waiting = await Core.outbox.count();
    if (waiting && !(await ui.confirm(`${waiting} change(s) haven't synced yet. They stay on this device and sync `
      + "the next time you sign in here. Sign out anyway?", { confirmLabel: "Sign out" }))) return;
    await Core.session.signOut();
    ui.toast("Signed out.");
  }

  async function changes() {
    const box = ui.section("Unsynced changes");
    const render = async () => {
      const pending = await Core.outbox.pending();
      const refused = (await Core.outbox.log()).filter((e) => e.item.user_id === Core.session.user.id).reverse();
      Core.clear(box).append(h("h2", {}, "Unsynced changes"));
      if (!pending.length) box.append(h("p", { class: "core-muted" }, "Everything is synced."));
      else {
        box.append(h("ul", { class: "core-list" }, pending.map((item) =>
          h("li", {}, item.label, h("small", { class: "core-muted" }, ` · queued ${new Date(item.created_at).toLocaleString()}`
            + (item.attempts ? `, ${item.attempts} attempt(s)` : ""))))));
        box.append(h("div", { class: "core-actions" },
          h("button", { type: "button", class: "core-button", onclick: () => Core.outbox.sync() }, "Sync now"),
          h("button", { type: "button", class: "core-button secondary", onclick: async () => {
            if (await ui.confirm("Discard every unsynced change on this device? They'll be lost.",
              { confirmLabel: "Discard", danger: true })) await Core.outbox.discardAll();
          } }, "Discard all")));
      }
      if (refused.length) {
        box.append(h("h3", {}, "Refused by the server"),
          h("p", { class: "core-muted" }, "These changes conflicted with newer data and were dropped."),
          h("ul", { class: "core-list" }, refused.slice(0, 20).map((e) =>
            h("li", {}, e.item.label, h("small", { class: "core-muted" },
              ` · ${e.status} ${e.detail || ""} · ${new Date(e.at).toLocaleString()}`)))));
      }
    };
    await render();
    return { box, off: Core.on("outbox:changed", render) };
  }

  function passwordForm() {
    const form = h("form", { class: "core-form", novalidate: true },
      ui.field("Current password", { name: "current_password", type: "password", autocomplete: "current-password", required: true }),
      ui.field("New password", { name: "new_password", type: "password", autocomplete: "new-password", required: true,
        minlength: 10, hint: "At least 10 characters. Your other devices are signed out." }),
      h("div", { class: "core-actions" }, h("button", { class: "core-button", type: "submit" }, "Change password")));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      ui.submitting(form, async () => {
        const { data } = await Core.api.post("/api/account/password", ui.values(form));
        form.reset();
        ui.toast(`Password changed. ${data.other_sessions_revoked} other session(s) signed out.`);
      });
    });
    return ui.section("Change password", form);
  }

  function sessions() {
    const button = h("button", { type: "button", class: "core-button secondary", onclick: async () => {
      if (!(await ui.confirm("Sign out on every device, including this one?", { confirmLabel: "Sign out everywhere" }))) return;
      try {
        await Core.api.post("/api/account/sign-out-everywhere");
        await Core.session.forget();
        ui.toast("Signed out on every device.");
      } catch (err) { ui.toast(ui.errorMessage(err), "error"); }
    } }, "Sign out everywhere");
    return ui.section("Devices", h("p", {}, "Lost a phone, or signed in somewhere you shouldn't stay signed in?"),
      h("div", { class: "core-actions" }, button));
  }

  function deletion(user) {
    if (user.is_owner) {
      return ui.section("Delete account",
        h("p", { class: "core-muted" }, "This is the protected owner account, so it can't be deleted."));
    }
    const form = h("form", { class: "core-form", novalidate: true },
      ui.field("Password", { name: "password", type: "password", autocomplete: "current-password", required: true }),
      h("div", { class: "core-actions" }, h("button", { class: "core-button danger", type: "submit" }, "Delete my account")));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!(await ui.confirm("Delete your account? This can't be undone.", { confirmLabel: "Delete", danger: true }))) return;
      ui.submitting(form, async () => {
        await Core.api.post("/api/account/delete", ui.values(form));
        await Core.outbox.discardAll();
        await Core.session.forget();
        ui.toast("Your account was deleted.");
      });
    });
    return ui.section("Delete account", h("p", {}, "Deletes your account and signs out every device."), form);
  }

  function about() {
    const server = h("dd", {}, "…");
    Core.api.get("/api/meta/version").then(({ data }) => { server.textContent = data.version; })
      .catch(() => { server.textContent = "unavailable offline"; });
    return ui.section("About",
      h("dl", { class: "core-dl" },
        h("dt", {}, "App version"), h("dd", {}, CLIENT_BUILD),
        h("dt", {}, "Server version"), server,
        h("dt", {}, "Template version"), h("dd", {}, APP_INFO.templateVersion)));
  }

  Core.router.add("/account", {
    title: "Account",
    access: "user",
    nav: { label: "Account", order: 90 },
    async render(view) {
      const user = Core.session.user;
      const pending = await changes();
      view.append(profile(user), pending.box, passwordForm(), sessions(), deletion(user), about());
      return pending.off; // the router calls this when leaving the screen
    },
  });
})();
