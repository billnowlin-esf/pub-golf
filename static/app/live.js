// App.live: one open connection to /api/live (server-sent events), so a
// score entered on one phone shows on the others without a refresh, and the
// festive theme changes everywhere at once.
//
// Read with fetch() rather than EventSource, so a dropped connection is
// retried on our own schedule. The request is a POST on purpose. Service
// workers from before 0.4.1 answer every GET under /api/ themselves, and a
// stream held open through one keeps it busy, so a new version could not
// take over until the stream ended. A POST goes straight to the network.
// Newer workers leave event streams alone, but a phone keeps its old worker
// until it updates, so the POST stays.
//
// Events (Core.on):
//   live:theme {theme}     the shared festive theme (on connect, and when it changes)
//   live:game {id, rev}    a game changed
//   live:bars              the bar directory changed
//   live:resync            connected again after a gap: anything may have changed
//   live:state {connected}
(() => {
  const QUIET_MS = 50000;          // the server sends something at least every 20 s
  const HIDDEN_GRACE_MS = 20000;   // keep listening this long after the app is put away
  const MAX_BACKOFF_MS = 30000;

  let controller = null;
  let connected = false;
  let everConnected = false;
  let backoff = 1000;
  let retryTimer = null;
  let quietTimer = null;
  let hiddenTimer = null;
  let wanted = false;

  function setConnected(value) {
    if (connected === value) return;
    connected = value;
    Core.emit("live:state", { connected });
  }

  function handle(event) {
    if (!event || typeof event.type !== "string") return;
    if (event.type === "hello") {
      backoff = 1000;
      setConnected(true);
      Core.emit("live:theme", { theme: event.theme });
      if (everConnected) Core.emit("live:resync", {});
      everConnected = true;
    } else if (event.type === "theme") {
      Core.emit("live:theme", { theme: event.theme });
    } else if (event.type === "game") {
      Core.emit("live:game", { id: event.id, rev: event.rev });
    } else if (event.type === "bars") {
      Core.emit("live:bars", {});
    }
  }

  function retry(ms) {
    clearTimeout(retryTimer);
    if (!wanted) return;
    retryTimer = setTimeout(connect, ms);
  }

  function drop() {
    clearTimeout(quietTimer);
    if (controller) { controller.abort(); controller = null; }
    setConnected(false);
  }

  async function connect() {
    clearTimeout(retryTimer);
    if (!wanted || controller) return;
    if (!navigator.onLine || document.visibilityState !== "visible") return;  // the listeners below reconnect
    const mine = new AbortController();
    controller = mine;
    const alive = () => {
      clearTimeout(quietTimer);
      quietTimer = setTimeout(() => { if (controller === mine) { drop(); retry(500); } }, QUIET_MS);
    };
    let wait = null;       // ms until the next attempt; null means "don't"
    try {
      alive();
      const response = await fetch("/api/live", {
        method: "POST",
        headers: { Accept: "text/event-stream", "X-Client-Build": CLIENT_BUILD },
        credentials: "same-origin",
        cache: "no-store",
        signal: mine.signal,
      });
      const min = response.headers.get("X-Min-Client-Build");
      if (min && Core.update) Core.update.checkMin(min);   // too old: update:required stops us below
      if (response.status === 401) {
        Core.emit("auth:unauthorized");     // signed out elsewhere; auth:changed starts us again
      } else if (!response.ok || !response.body) {
        wait = backoff;
        backoff = Math.min(backoff * 2, MAX_BACKOFF_MS);
      } else {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let bye = false;
        while (!bye) {
          const { value, done } = await reader.read();
          if (done) break;
          alive();
          buffer += decoder.decode(value, { stream: true });
          let cut;
          while ((cut = buffer.indexOf("\n\n")) !== -1) {
            const frame = buffer.slice(0, cut);
            buffer = buffer.slice(cut + 2);
            for (const line of frame.split("\n")) {
              if (!line.startsWith("data:")) continue;       // ": ping" keeps the connection warm
              let event = null;
              try { event = JSON.parse(line.slice(5)); } catch (err) { /* not ours; skip */ }
              if (event && event.type === "bye") bye = true;
              else handle(event);
            }
          }
        }
        // The server ended the stream (a deploy, or its regular hand-over): come
        // straight back, spread out so every phone doesn't reconnect in the same instant.
        wait = 300 + Math.random() * 1200;
      }
    } catch (err) {
      if (controller === mine) {             // a real failure, not our own abort
        wait = backoff;
        backoff = Math.min(backoff * 2, MAX_BACKOFF_MS);
      }
    } finally {
      if (controller === mine) {
        controller = null;
        clearTimeout(quietTimer);
        setConnected(false);
        if (wait !== null) retry(wait);
      }
    }
  }

  function sync() {
    wanted = !!Core.session.user && !(Core.update && Core.update.required);
    if (!wanted) { clearTimeout(retryTimer); drop(); everConnected = false; return; }
    connect();
  }

  document.addEventListener("visibilitychange", () => {
    clearTimeout(hiddenTimer);
    if (document.visibilityState === "visible") { backoff = 1000; connect(); }
    else hiddenTimer = setTimeout(() => { if (document.visibilityState !== "visible") drop(); }, HIDDEN_GRACE_MS);
  });
  window.addEventListener("online", () => { backoff = 1000; connect(); });
  window.addEventListener("offline", drop);
  window.addEventListener("pagehide", drop);
  Core.on("auth:changed", sync);
  Core.on("app:ready", sync);
  Core.on("update:required", sync);     // the app is covered until it updates; nothing to listen for

  App.live = { get connected() { return connected; } };
})();
