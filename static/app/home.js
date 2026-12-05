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
        h("p", {}, `Welcome to ${APP_INFO.name}.`)));
    },
  });
})();
