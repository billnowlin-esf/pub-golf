// Promise wrapper over the core IndexedDB database (named after the app slug).
// Stores: outbox (queued writes), outbox_log (refused writes), kv (small values).
// Apps that need their own stores should open a separate database
// (for example APP_INFO.slug + "-app") so core upgrades never collide with them.
Core.idb = (() => {
  const NAME = APP_INFO.slug;
  const VERSION = 1;
  let opening = null;

  function open() {
    if (!opening) {
      opening = new Promise((resolve, reject) => {
        const req = indexedDB.open(NAME, VERSION);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains("outbox")) db.createObjectStore("outbox", { keyPath: "qid", autoIncrement: true });
          if (!db.objectStoreNames.contains("outbox_log")) db.createObjectStore("outbox_log", { keyPath: "lid", autoIncrement: true });
          if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv", { keyPath: "k" });
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => { opening = null; reject(req.error); };
      });
    }
    return opening;
  }

  // Run fn(store) in one transaction; resolves with fn's request result once committed.
  async function run(storeName, mode, fn) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, mode);
      let result;
      const req = fn(tx.objectStore(storeName));
      if (req) req.onsuccess = () => { result = req.result; };
      tx.oncomplete = () => resolve(result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  }

  return {
    get: (store, key) => run(store, "readonly", (s) => s.get(key)),
    all: (store) => run(store, "readonly", (s) => s.getAll()),
    count: (store) => run(store, "readonly", (s) => s.count()),
    put: (store, value) => run(store, "readwrite", (s) => s.put(value)),
    del: (store, key) => run(store, "readwrite", (s) => s.delete(key)),
    clear: (store) => run(store, "readwrite", (s) => s.clear()),
    // Read-modify-write in one transaction: fn(oldValue) returns the new value.
    async update(store, key, fn) {
      const db = await open();
      return new Promise((resolve, reject) => {
        const tx = db.transaction(store, "readwrite");
        const s = tx.objectStore(store);
        let next;
        const getReq = s.get(key);
        getReq.onsuccess = () => { next = fn(getReq.result); s.put(next); };
        tx.oncomplete = () => resolve(next);
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    },
  };
})();
