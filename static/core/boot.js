// Starts the app. Loaded last, after the app's own scripts have registered
// their screens (Core.router.add) and listeners.
(async () => {
  Core.ui.start();
  Core.update.start();
  // Open straight away with the last known user (works offline), then ask the server.
  const cached = await Core.idb.get("kv", "user").catch(() => null);
  if (cached) Core.session.user = cached.v;
  Core.router.start();
  Core.outbox.start();
  await Core.session.refresh();
  Core.emit("app:ready", { user: Core.session.user });
})();
