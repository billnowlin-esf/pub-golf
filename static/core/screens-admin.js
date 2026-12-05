// Admin: overview, Logs (the event log) and Users. Admins only; the server
// checks again on every request.
(() => {
  const { h, ui } = Core;

  function adminTabs(active) {
    const tabs = [["/admin", "Overview"], ["/admin/logs", "Logs"], ["/admin/users", "Users"]];
    return h("nav", { class: "core-tabs", "aria-label": "Admin" }, tabs.map(([path, label]) =>
      h("a", { href: "#" + path, class: path === active ? "active" : null, "aria-current": path === active ? "page" : null }, label)));
  }

  Core.router.add("/admin", {
    title: "Admin",
    access: "admin",
    nav: { label: "Admin", order: 80 },
    async render(view) {
      view.append(adminTabs("/admin"));
      const { data } = await Core.api.get("/api/admin/stats");
      const backup = data.last_backup_error
        ? h("span", { class: "core-bad" }, "failed: " + data.last_backup_error)
        : data.last_backup_at ? Core.formatTime(data.last_backup_at) : "not yet (runs on a timer)";
      view.append(ui.section("Overview", h("dl", { class: "core-dl" },
        h("dt", {}, "Users"), h("dd", {}, data.users),
        h("dt", {}, "Admins"), h("dd", {}, data.admins),
        h("dt", {}, "Active sessions"), h("dd", {}, data.active_sessions),
        h("dt", {}, "Last encrypted backup"), h("dd", {}, backup))));
    },
  });

  function detailText(detail) {
    if (!detail || typeof detail !== "object") return "";
    return Object.entries(detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
  }

  Core.router.add("/admin/logs", {
    title: "Logs",
    access: "admin",
    render(view) {
      const levels = ["", "debug", "info", "warning", "error"];
      const filters = h("form", { class: "core-filters" },
        ui.field("Category", { name: "category", placeholder: "any", maxlength: 32, autocapitalize: "none" }),
        ui.field("Level", { tag: "select", name: "level" }),
        h("div", { class: "core-actions" }, h("button", { class: "core-button", type: "submit" }, "Filter")));
      const select = filters.querySelector("select");
      levels.forEach((l) => select.append(h("option", { value: l }, l || "any")));
      const body = h("ol", { class: "core-log" });
      const more = h("button", { type: "button", class: "core-button secondary", hidden: true }, "Load older");
      const status = h("p", { class: "core-muted" });
      let before = null;

      async function load(reset) {
        if (reset) { Core.clear(body); before = null; }
        const params = new URLSearchParams({ limit: "100" });
        const f = ui.values(filters);
        if (f.category) params.set("category", f.category.trim());
        if (f.level) params.set("level", f.level);
        if (before) params.set("before_id", String(before));
        status.textContent = "Loading…";
        try {
          const { data } = await Core.api.get("/api/admin/logs?" + params);
          for (const e of data.events) {
            const who = e.username || (e.user_id ? "user #" + e.user_id : "");
            body.append(h("li", { class: "level-" + e.level },
              h("div", { class: "core-log-head" },
                h("strong", {}, e.event),
                h("span", { class: "core-log-tag" }, e.category),
                e.level !== "info" ? h("span", { class: "core-log-tag level" }, e.level) : null),
              h("div", { class: "core-muted" }, [Core.formatTime(e.at), who, e.ip].filter(Boolean).join(" · ")),
              e.detail && Object.keys(e.detail).length ? h("div", { class: "core-detail" }, detailText(e.detail)) : null));
          }
          before = data.next_before_id;
          more.hidden = !before;
          status.textContent = body.children.length ? "" : "No events match.";
        } catch (err) {
          status.textContent = ui.errorMessage(err);
        }
      }

      filters.addEventListener("submit", (e) => { e.preventDefault(); load(true); });
      more.addEventListener("click", () => load(false));
      view.append(adminTabs("/admin/logs"), ui.section("Logs", filters, body, status,
        h("div", { class: "core-actions" }, more)));
      load(true);
    },
  });

  Core.router.add("/admin/users", {
    title: "Users",
    access: "admin",
    async render(view) {
      const { data } = await Core.api.get("/api/admin/users");
      const me = Core.session.user;
      const rows = data.users.map((u) => {
        const toggle = h("input", { type: "checkbox", checked: u.is_admin, disabled: u.is_owner,
          "aria-label": `Admin: ${u.username}` });
        toggle.addEventListener("change", async () => {
          const want = toggle.checked;
          if (u.id === me.id && !want && !(await ui.confirm("Remove your own admin rights?", { confirmLabel: "Remove", danger: true }))) {
            toggle.checked = true;
            return;
          }
          toggle.disabled = true;
          try {
            await Core.api.put(`/api/admin/users/${u.id}/admin`, { is_admin: want });
            ui.toast(`${u.username} is ${want ? "now" : "no longer"} an admin.`);
            if (u.id === me.id) await Core.session.refresh();
          } catch (err) {
            toggle.checked = !want;
            ui.toast(ui.errorMessage(err), "error");
          } finally {
            toggle.disabled = u.is_owner;
          }
        });
        return h("tr", {},
          h("td", {}, u.username, u.is_owner ? h("span", { class: "core-badge" }, "owner") : null),
          h("td", {}, u.display_name || ""), h("td", {}, Core.formatTime(u.created_at)), h("td", {}, toggle));
      });
      view.append(adminTabs("/admin/users"), ui.section("Users",
        h("div", { class: "core-scroll" }, h("table", { class: "core-table" },
          h("thead", {}, h("tr", {}, ["Username", "Display name", "Joined", "Admin"].map((c) => h("th", {}, c)))),
          h("tbody", {}, rows))),
        h("p", { class: "core-muted" }, "The owner keeps admin rights. Admin changes are recorded in Logs.")));
    },
  });
})();
