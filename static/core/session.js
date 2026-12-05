// Who is signed in. Core.session.user is null or {id, username, display_name,
// is_admin, is_owner}. The last known user is kept in IndexedDB so the app
// opens offline; the server still decides on every request.
//
// Events: auth:changed {user}.
Core.session = (() => {
  const session = { user: null, bootstrapAvailable: false };

  // Emits auth:changed when the user (or what they may do) changed, or when force is set.
  async function setUser(user, force) {
    const before = session.user;
    session.user = user;
    if (user) await Core.idb.put("kv", { k: "user", v: user });
    else await Core.idb.del("kv", "user");
    // Cached API responses belong to whoever was signed in: never show them to someone else.
    if (!user || (before && before.id !== user.id)) clearApiCache();
    if (force || JSON.stringify(before) !== JSON.stringify(user)) Core.emit("auth:changed", { user });
  }

  function clearApiCache() {
    if (navigator.serviceWorker && navigator.serviceWorker.controller) {
      navigator.serviceWorker.controller.postMessage({ type: "CLEAR_API_CACHE" });
    }
  }

  async function fetchBootstrap() {
    try {
      return !!(await Core.api.get("/api/admin/bootstrap")).data.available;
    } catch (err) {
      return false;
    }
  }

  // Ask the server who we are. Offline (or while the server is starting),
  // keep the last known user: the server still checks every request.
  session.refresh = async function refresh() {
    let user;
    try {
      user = (await Core.api.get("/api/account/me")).data;
    } catch (err) {
      if (err.status !== 401) {
        if (!session.user) {
          const cached = await Core.idb.get("kv", "user");
          if (cached) await setUser(cached.v);
        }
        return session.user;
      }
      user = null;
    }
    // The bootstrap status needs a session, so anonymous visitors can't tell
    // whether a server still has no admin.
    const before = session.bootstrapAvailable;
    session.bootstrapAvailable = user && !user.is_admin ? await fetchBootstrap() : false;
    await setUser(user, before !== session.bootstrapAvailable);
    return session.user;
  };

  session.checkBootstrap = async function checkBootstrap() {
    session.bootstrapAvailable = session.user && !session.user.is_admin ? await fetchBootstrap() : false;
    return session.bootstrapAvailable;
  };

  session.signIn = async function signIn(username, password) {
    await Core.api.post("/api/auth/login", { username, password });
    return session.refresh();
  };

  session.register = async function register(username, password, displayName) {
    await Core.api.post("/api/auth/register", { username, password, display_name: displayName || "" });
    return session.refresh();
  };

  session.bootstrap = async function bootstrap(bootstrapPassword) {
    await Core.api.post("/api/admin/bootstrap", { bootstrap_password: bootstrapPassword });
    return session.refresh();
  };

  // After the server has ended the session (sign out, sign out everywhere, delete).
  session.forget = () => setUser(null);

  session.signOut = async function signOut() {
    try { await Core.api.post("/api/auth/logout"); } catch (err) { /* signed out locally either way */ }
    await setUser(null);
  };

  Core.on("auth:unauthorized", () => { if (session.user) setUser(null); });
  return session;
})();
