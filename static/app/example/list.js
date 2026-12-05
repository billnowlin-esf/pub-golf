// Example feature: a shared list. App-owned and removable
// (scripts/new_app.py --drop-example deletes it with its API and table).
//
// Shows the offline pattern end to end:
//   * reads come from the API (the service worker serves the last copy offline);
//   * every change goes through Core.outbox with a client-made id, so it's
//     queued while offline and can't be applied twice;
//   * the entity key "example_item:<id>" is the server's fence key, so an
//     older change from this device never overwrites a newer one;
//   * the list shows queued changes on top of the server's copy straight away.
App.exampleList = (() => {
  const { h, ui } = Core;
  const PATH = "/api/example/items";
  const entity = (id) => "example_item:" + id;

  // Server items with this user's queued changes applied, oldest first.
  async function merged() {
    let items = [];
    let note = "";
    try {
      const res = await Core.api.get(PATH);
      items = res.data.items;
      if (res.fromCache) note = "Offline: showing the last copy saved on this device.";
    } catch (err) {
      note = ui.errorMessage(err);
    }
    const byId = new Map(items.map((i) => [i.id, { ...i, pending: false }]));
    for (const q of await Core.outbox.pending()) {
      if (!q.path.startsWith(PATH + "/")) continue;
      const id = q.path.slice(PATH.length + 1);
      if (q.method === "DELETE") byId.delete(id);
      else byId.set(id, { ...(byId.get(id) || { id, created_by: Core.session.user.username }), ...q.body, pending: true });
    }
    return { items: [...byId.values()], note };
  }

  function save(item, changes, label) {
    const body = { text: item.text, done: item.done, ...changes };
    return Core.outbox.enqueue({ method: "PUT", path: `${PATH}/${item.id}`, body, entity: entity(item.id), label });
  }

  function remove(item) {
    return Core.outbox.enqueue({ method: "DELETE", path: `${PATH}/${item.id}`, entity: entity(item.id),
      label: `Delete "${item.text}"` });
  }

  function row(item) {
    const box = h("input", { type: "checkbox", checked: item.done, "aria-label": `Done: ${item.text}` });
    box.addEventListener("change", () => save(item, { done: box.checked },
      `${box.checked ? "Tick" : "Untick"} "${item.text}"`));
    return h("li", { class: "example-item" + (item.done ? " done" : "") },
      box,
      h("span", { class: "example-text" }, item.text),
      item.pending ? h("span", { class: "core-badge", title: "Not synced yet" }, "queued") : null,
      h("small", { class: "core-muted" }, item.created_by ? "by " + item.created_by : ""),
      h("button", { type: "button", class: "core-button secondary small", "aria-label": `Delete ${item.text}`,
        onclick: async () => {
          if (await ui.confirm(`Delete "${item.text}"?`, { confirmLabel: "Delete", danger: true })) remove(item);
        } }, "Delete"));
  }

  Core.router.add("/example", {
    title: "Shared list",
    access: "user",
    nav: { label: "List", order: 10 },
    async render(view) {
      const list = h("ul", { class: "example-list" });
      const note = h("p", { class: "core-muted", role: "status" });
      const form = h("form", { class: "example-add" },
        h("input", { name: "text", maxlength: 200, required: true, placeholder: "Add an item", "aria-label": "New item" }),
        h("button", { class: "core-button", type: "submit" }, "Add"));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const text = form.elements.text.value.trim();
        if (!text) return;
        form.reset();
        await save({ id: Core.uuid(), text, done: false }, {}, `Add "${text}"`);
      });

      // One draw at a time; a request made during a draw runs once it ends.
      let drawing = false;
      let again = false;
      async function draw() {
        if (drawing) { again = true; return; }
        drawing = true;
        try {
          do {
            again = false;
            const { items, note: text } = await merged();
            note.textContent = text;
            Core.clear(list).append(...items.map(row));
            if (!items.length) list.append(h("li", { class: "core-muted" }, "Nothing here yet."));
          } while (again);
        } finally {
          drawing = false;
        }
      }

      view.append(ui.section("Shared list",
        h("p", { class: "core-muted" }, "Everyone signed in sees the same list. Changes made offline sync later."),
        form, note, list));
      await draw();
      const offs = [Core.on("outbox:changed", draw), Core.on("outbox:refused", draw)];
      const timer = setInterval(draw, 15000);
      return () => { offs.forEach((off) => off()); clearInterval(timer); };
    },
  });

  return { merged };
})();
