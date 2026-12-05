// Hash router: #/path. Screens register themselves:
//
//   Core.router.add("/example", {
//     title: "Shared list",
//     access: "user",          // "guest" (signed out only), "user", "admin" or "any"
//     nav: { label: "List", order: 10 },  // optional: show in the top navigation;
//                                         // nav.visible(user) can hide it further
//     render(view, params) {}  // fill the view element; may be async; may return a cleanup function
//   });
//
// Paths may hold one parameter segment, e.g. "/items/:id".
Core.router = (() => {
  const routes = [];
  let cleanup = null;
  let home = { user: "/", guest: "/sign-in" };

  function add(path, screen) {
    const keys = [];
    const pattern = new RegExp("^" + path.replace(/:([a-z_]+)/g, (_, k) => { keys.push(k); return "([^/]+)"; }) + "$");
    routes.push({ path, pattern, keys, access: "user", ...screen });
  }

  function allowed(route, user) {
    if (route.access === "any") return true;
    if (route.access === "guest") return !user;
    if (route.access === "admin") return !!(user && user.is_admin);
    return !!user;
  }

  function current() {
    const hash = location.hash.replace(/^#/, "") || "/";
    return hash.split("?")[0];
  }

  function match(path) {
    for (const route of routes) {
      const m = route.pattern.exec(path);
      if (m) {
        const params = {};
        route.keys.forEach((k, i) => { params[k] = decodeURIComponent(m[i + 1]); });
        return { route, params };
      }
    }
    return null;
  }

  function go(path) {
    if (current() === path) render();
    else location.hash = "#" + path;
  }

  // Each render gets a fresh container. If the user moves on while a screen is
  // still loading, its late output lands in a detached element and its cleanup
  // runs at once, so two screens never mix.
  let renderCount = 0;
  async function render() {
    const token = ++renderCount;
    const user = Core.session.user;
    const view = document.getElementById("core-view");
    const found = match(current());
    if (!found || !allowed(found.route, user)) {
      go(user ? home.user : home.guest);
      return;
    }
    if (typeof cleanup === "function") { try { cleanup(); } catch (e) { console.error(e); } }
    cleanup = null;
    const container = Core.h("div", { class: "core-screen" });
    Core.clear(view).append(container);
    document.title = found.route.title ? `${found.route.title} · ${APP_INFO.shortName}` : APP_INFO.name;
    renderNav(found.route);
    let result = null;
    try {
      result = await found.route.render(container, found.params);
    } catch (err) {
      console.error(err);
      Core.clear(container).append(Core.ui.errorBox(err));
    }
    if (token !== renderCount) {
      if (typeof result === "function") result();
      return;
    }
    cleanup = result;
    view.focus({ preventScroll: true });
  }

  function renderNav(active) {
    const nav = Core.clear(document.getElementById("core-nav"));
    const user = Core.session.user;
    const items = routes
      .filter((r) => r.nav && allowed(r, user) && (!r.nav.visible || r.nav.visible(user)))
      .sort((a, b) => a.nav.order - b.nav.order);
    for (const r of items) {
      nav.append(Core.h("a", { href: "#" + r.path, class: r === active ? "active" : null,
        "aria-current": r === active ? "page" : null }, r.nav.label));
    }
  }

  function start() {
    window.addEventListener("hashchange", render);
    Core.on("auth:changed", render);
    render();
  }

  // Apps can change where users land: Core.router.setHome({ user: "/scores" }).
  function setHome(next) { home = { ...home, ...next }; }

  return { add, go, render, start, setHome, current };
})();
