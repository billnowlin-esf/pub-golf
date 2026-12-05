// The home screen. App-owned: replace it with your app's own.
(() => {
  const { h, ui } = Core;

  Core.router.add("/", {
    title: "Home",
    access: "user",
    nav: { label: "Home", order: 0 },
    render(view) {
      const user = Core.session.user;
      view.append(ui.section(`Hello, ${user.display_name || user.username}`,
        h("p", {}, `${APP_INFO.name} is running on the PWA template. It installs to the home screen, `
          + "opens offline, and queues changes until the server can take them."),
        h("ul", { class: "core-list" },
          h("li", {}, h("a", { href: "#/example" }, "Shared list"), ": the example feature. Try it offline."),
          h("li", {}, h("a", { href: "#/account" }, "Account"), ": password, devices, unsynced changes."),
          user.is_admin ? h("li", {}, h("a", { href: "#/admin/logs" }, "Admin > Logs"), ": every change, recorded.") : null)));
    },
  });
})();
