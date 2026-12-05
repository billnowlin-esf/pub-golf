// Offline outbox. Every write that must survive being offline goes through
// Core.outbox.enqueue() instead of Core.api directly:
//
//   * The item is stored in IndexedDB first, then sent. Nothing is lost if the
//     network is down, the request times out, or the tab closes.
//   * Each item carries X-Device-Id and X-Device-Seq. The sequence number counts
//     up per entity on this device, so the server's fence (core/fence.py) can
//     refuse an older change that arrives after a newer one.
//   * Items are sent in order. A retryable failure (offline, timeout, 5xx, 429,
//     503 while the server starts) stops the queue and retries with backoff.
//   * A final refusal (404, 409, 410, 422, other 4xx) drops the item and logs it
//     to the outbox_log store, shown on the Account screen.
//   * 401 pauses the queue until someone signs in again; 426 pauses it until
//     the app updates. Neither drops anything.
//   * Items belong to the user who made them. If someone else signs in on this
//     device, the first user's items wait until that user signs in again.
//
// Events: outbox:changed {pending}, outbox:applied {item, data}, outbox:refused {entry}.
Core.outbox = (() => {
  let syncing = false;
  let rerun = false;
  let retryTimer = null;
  let backoff = 2000;

  async function deviceId() {
    let row = await Core.idb.get("kv", "device_id");
    if (!row) {
      row = { k: "device_id", v: Core.uuid() };
      await Core.idb.put("kv", row);
    }
    return row.v;
  }

  async function nextSeq(entity) {
    const row = await Core.idb.update("kv", "seq:" + entity, (old) => ({ k: "seq:" + entity, v: (old ? old.v : 0) + 1 }));
    return row.v;
  }

  // Items for the signed-in user, oldest first.
  async function pending() {
    const user = Core.session.user;
    if (!user) return [];
    return (await Core.idb.all("outbox")).filter((item) => item.user_id === user.id);
  }
  const count = async () => (await pending()).length;
  const log = () => Core.idb.all("outbox_log");

  async function announce() {
    Core.emit("outbox:changed", { pending: await count() });
  }

  // entity: the fence key the server checks, e.g. "example_item:<id>".
  async function enqueue({ method, path, body, entity, label }) {
    if (!entity) throw new Error("outbox items need an entity (the server's fence key)");
    if (!Core.session.user) throw new Error("sign in before queueing changes");
    const item = { method, path, body, entity, label: label || `${method} ${path}`,
      user_id: Core.session.user.id, seq: await nextSeq(entity), created_at: Date.now(), attempts: 0 };
    item.qid = await Core.idb.put("outbox", item);
    await announce();
    sync();
    return item;
  }

  function schedule(ms) {
    clearTimeout(retryTimer);
    retryTimer = setTimeout(sync, ms);
  }

  async function sync() {
    if (syncing) { rerun = true; return; }
    if (!Core.session.user || Core.update.required) return; // paused until sign-in / update
    syncing = true;
    rerun = false;
    clearTimeout(retryTimer);
    try {
      const device = await deviceId();
      for (const item of await pending()) {
        try {
          const res = await Core.api.request(item.method, item.path, {
            body: item.body,
            headers: { "X-Device-Id": device, "X-Device-Seq": String(item.seq) },
          });
          await Core.idb.del("outbox", item.qid);
          backoff = 2000;
          Core.emit("outbox:applied", { item, data: res.data });
        } catch (err) {
          if (!(err instanceof Core.api.ApiError)) throw err;
          if (err.status === 401 || err.status === 426) { rerun = false; break; }
          if (err.retryable) {
            item.attempts += 1;
            await Core.idb.put("outbox", item);
            schedule(err.retryAfter ? err.retryAfter * 1000 : backoff);
            backoff = Math.min(backoff * 2, 60000);
            rerun = false;
            break;
          }
          await Core.idb.del("outbox", item.qid);
          const entry = { item, status: err.status, detail: err.detail, at: Date.now() };
          await Core.idb.put("outbox_log", entry);
          console.warn("outbox: the server refused a queued change; it was dropped", entry);
          Core.emit("outbox:refused", entry);
        }
      }
    } finally {
      syncing = false;
      await announce();
      if (rerun) setTimeout(sync, 0);
    }
  }

  function start() {
    window.addEventListener("online", sync);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") sync(); });
    setInterval(sync, 30000);
    Core.on("auth:changed", () => sync());
    announce();
    sync();
  }

  // Drop the signed-in user's queued changes (Account screen, after a confirm).
  async function discardAll() {
    for (const item of await pending()) await Core.idb.del("outbox", item.qid);
    await announce();
  }

  return { enqueue, pending, count, log, sync, start, discardAll, deviceId };
})();
