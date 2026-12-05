// Settings: how the app looks on this phone, and the festive theme everyone shares.
(() => {
  const { h, ui } = Core;
  const U = App.util;

  function festive() {
    const grid = h("div", { class: "pg-theme-grid", role: "group", "aria-label": "Festive theme" });
    let busy = false;
    const draw = () => {
      Core.clear(grid).append(...App.theme.SEASONS.map((season) => {
        const on = season.value === App.theme.season;
        return h("button", { type: "button", class: "pg-theme-option" + (on ? " on" : ""), disabled: busy,
          "aria-pressed": on ? "true" : "false",
          onclick: async () => {
            if (on || busy) return;
            busy = true;
            draw();
            try {
              await App.theme.saveSeason(season.value);
              ui.toast(season.value === "none" ? "Festive theme off, for everyone." : `${season.label} it is, for everyone.`);
            } catch (err) {
              ui.toast(ui.errorMessage(err), "error");
            } finally {
              busy = false;
              draw();
            }
          } },
        h("span", { class: "pg-theme-emoji", "aria-hidden": "true" }, season.emoji), h("span", {}, season.label));
      }));
    };
    draw();
    return { grid, draw };
  }

  Core.router.add("/settings", {
    title: "Settings",
    access: "user",
    render(view) {
      const user = Core.session.user;
      const seasons = festive();
      const appearance = U.segmented({ options: App.theme.APPEARANCES, value: App.theme.appearance,
        label: "Appearance", onChange: (value) => App.theme.setAppearance(value) });
      const off = Core.on("theme:changed", () => { seasons.draw(); appearance.select(App.theme.appearance); });

      view.append(h("div", { class: "pg-stack" },
        h("header", { class: "pg-head" }, h("h1", {}, "Settings")),
        h("section", { class: "pg-card" }, h("h2", {}, "Appearance"),
          h("div", { class: "pg-stack" }, appearance,
            h("p", { class: "pg-hint" }, "Auto follows this phone's light or dark setting. Only this device changes."))),
        h("section", { class: "pg-card" }, h("h2", {}, "Festive theme"),
          h("div", { class: "pg-stack" }, seasons.grid,
            h("p", { class: "pg-hint" }, "One theme for the whole crew: change it here and every phone changes with it."))),
        h("section", { class: "pg-card pg-card-flush" },
          h("ul", { class: "pg-list" },
            h("li", {}, h("a", { class: "pg-row", href: "#/account" }, U.avatar(user.display_name || user.username),
              h("span", { class: "pg-row-main" }, h("strong", {}, user.display_name || user.username),
                h("small", {}, "Password, devices, sign out")),
              h("span", { class: "pg-row-end" }, U.icon("right")))),
            h("li", {}, h("a", { class: "pg-row", href: "#/crew" }, U.icon("users"),
              h("span", { class: "pg-row-main" }, h("strong", {}, "Crew"), h("small", {}, "Invite people, see what happened")),
              h("span", { class: "pg-row-end" }, U.icon("right")))))),
        h("p", { class: "pg-hint" }, `${APP_INFO.name} ${CLIENT_BUILD} · Map data © OpenStreetMap contributors`)));
      return off;
    },
  });
})();
