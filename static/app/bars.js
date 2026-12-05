// Bars: the shared directory of places to play, as a list or on a map, and the
// sheet that adds or edits one. App.bars.edit() opens that sheet for other
// screens (Setup adds a bar while editing a hole).
(() => {
  const { h, ui } = Core;
  const U = App.util;

  const MODES = [{ value: "list", label: "List", icon: "note" }, { value: "map", label: "Map", icon: "map" }];
  let mode = "list";           // List or Map, remembered for this session
  const PICK_ZOOM = 17;

  const located = (bar) => bar && bar.lat !== null && bar.lat !== undefined && bar.lng !== null && bar.lng !== undefined;
  const fold = (text) => String(text || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLocaleLowerCase();
  const reportError = (err) => ui.toast(ui.errorMessage(err), "error");

  // --- the add/edit sheet ------------------------------------------------------------
  function edit(bar, { name, onSaved } = {}) {
    const editing = !!(bar && bar.id);
    let picker = null;           // the small map
    let point = located(bar) ? { lat: Number(bar.lat), lng: Number(bar.lng) } : null;

    return U.sheet({
      title: editing ? "Edit bar" : "Add a bar",
      className: "pg-bar-sheet",
      onClose() { if (picker) { picker.destroy(); picker = null; } },
      render(body, close) {
        const nameField = ui.field("Name", { name: "name", required: true, maxlength: 80, autocomplete: "off",
          placeholder: "Galway Bay", value: editing ? bar.name : (name || (bar && bar.name) || "") });
        const addressField = ui.field("Address", { name: "address", maxlength: 160, autocomplete: "off",
          placeholder: "500 W Diversey Pkwy", value: (bar && bar.address) || "" });
        const notesField = ui.field("Notes", { tag: "textarea", name: "notes", maxlength: 500, rows: 2,
          placeholder: "Cash only, strict door" });
        const nameInput = nameField.querySelector("input");
        const addressInput = addressField.querySelector("input");
        notesField.querySelector("textarea").value = (bar && bar.notes) || "";

        // Find on the map: the search box follows the name and address until it's typed in.
        const findField = ui.field("Find on the map", { type: "search", maxlength: 80, autocomplete: "off",
          enterkeyhint: "search", placeholder: "Bar name or street address" });
        const findInput = findField.querySelector("input");
        let findTouched = false;
        const suggestion = () => [nameInput.value.trim(), addressInput.value.trim()].filter(Boolean).join(", ").slice(0, 80);
        findInput.value = suggestion();
        const follow = () => { if (!findTouched) findInput.value = suggestion(); };
        nameInput.addEventListener("input", follow);
        addressInput.addEventListener("input", follow);
        findInput.addEventListener("input", () => { findTouched = true; });
        const findButton = U.button("Find", { icon: "search", onclick: () => find() });
        findInput.addEventListener("keydown", (e) => {
          if (e.key === "Enter") { e.preventDefault(); find(); }
        });
        const findRow = h("div", { class: "pg-bar-find" });
        findInput.replaceWith(findRow);
        findRow.append(findInput, findButton);
        const results = h("div", { class: "pg-bar-results", "aria-live": "polite" });

        const mapEl = h("div", { class: "pg-bar-pick-map" });
        const hint = h("p", { class: "pg-hint" });
        const locateButton = U.button("Use my location", { icon: "locate", small: true, onclick: () => useMyLocation() });
        const removeButton = U.button("Remove location", { icon: "x", small: true, kind: "ghost",
          onclick: () => setPoint(null) });

        const save = U.button("Save", { kind: "primary", type: "submit", icon: "check" });
        const remove = editing ? U.button("Delete bar", { kind: "danger", icon: "trash", onclick: () => removeBar() }) : null;

        const form = h("form", { class: "pg-form", novalidate: true },
          nameField, addressField, notesField,
          h("h3", {}, "Location"),
          findField, results,
          mapEl, hint,
          h("div", { class: "pg-actions" }, locateButton, removeButton),
          h("div", { class: "pg-actions " + (editing ? "pg-bar-save-row" : "pg-actions-end") }, remove, save));
        body.append(form);

        function setPoint(next, { center = false } = {}) {
          point = next ? { lat: Number(next.lat), lng: Number(next.lng) } : null;
          if (picker) {
            picker.setPicker(point, { onMove: (moved) => { point = moved; } });
            if (point && center) picker.setView(point, Math.max(picker.map.getZoom(), PICK_ZOOM));
          }
          removeButton.classList.toggle("pg-hidden", !point);
          hint.textContent = point
            ? "Drag the pin or tap the map to fine-tune."
            : "No location yet. Find it above, tap the map, or use your location.";
        }

        // quiet: the search the sheet runs by itself when it opens with a name.
        // It says nothing when it can't be made.
        let searching = false;
        async function find({ quiet = false } = {}) {
          const q = findInput.value.trim().replace(/\s+/g, " ");
          if (searching) return;
          Core.clear(results);
          if (q.length < 2) {
            if (!quiet) results.append(h("p", { class: "pg-hint" }, "Type at least two letters to search."));
            return;
          }
          searching = true;
          findButton.disabled = true;
          results.append(h("p", { class: "pg-hint" }, "Searching…"));
          try {
            const { data } = await Core.api.get("/api/map/search?q=" + encodeURIComponent(q.slice(0, 80)));
            Core.clear(results);
            const found = (data && data.results) || [];
            if (!found.length) {
              results.append(h("p", { class: "pg-hint" }, `Nothing in Chicago is called “${q}” on the map. `
                + "Search for its street address or a place next to it, or tap the map below to put the pin there yourself."));
              return;
            }
            // The server tries simpler forms of a search that finds nothing, and says which one matched.
            const matched = String((data && data.matched) || q);
            if (fold(matched) !== fold(q)) {
              results.append(h("p", { class: "pg-hint" },
                `Nothing is called “${q}” on the map. Closest, for “${matched}”:`));
            }
            const list = h("ul", { class: "pg-pick" });
            for (const place of found) {
              const pick = h("button", { type: "button",
                onclick: () => {
                  for (const other of list.querySelectorAll("button")) other.classList.remove("on");
                  pick.classList.add("on");
                  if (!nameInput.value.trim() && place.name) nameInput.value = place.name.slice(0, 80);
                  if (!addressInput.value.trim() && place.address) addressInput.value = place.address.slice(0, 160);
                  setPoint(place, { center: true });
                } },
              U.icon("pin"),
              h("span", { class: "pg-grow" }, place.name || place.address,
                place.address && place.name ? h("small", {}, place.address) : null));
              list.append(h("li", {}, pick));
            }
            results.append(list);
          } catch (err) {
            Core.clear(results);
            if (!quiet) results.append(U.notice(ui.errorMessage(err), "warn"));
          } finally {
            searching = false;
            findButton.disabled = false;
          }
        }

        function useMyLocation() {
          if (!picker) return;
          locateButton.disabled = true;
          picker.locate()
            .then((here) => { if (picker) setPoint(here, { center: true }); })
            .catch(reportError)
            .finally(() => { locateButton.disabled = false; });
        }

        async function removeBar() {
          const n = bar.games || 0;
          const keep = n > 0
            ? `${U.plural(n, "game")} ${n === 1 ? "uses" : "use"} it and will keep its name.`
            : "Games that already use it keep its name.";
          let sure = false;
          try {
            sure = await ui.confirm(`Delete “${bar.name}”? ${keep}`, { confirmLabel: "Delete", danger: true });
          } catch (err) { reportError(err); }
          if (!sure) return;
          try {
            await App.store.deleteBar(bar);
            close();
            ui.toast("Bar deleted.");
          } catch (err) {
            reportError(err);
          }
        }

        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const values = ui.values(form);
            const saved = {
              name: (values.name || "").trim(),
              address: (values.address || "").trim(),
              notes: (values.notes || "").trim(),
              lat: point ? point.lat : null,
              lng: point ? point.lng : null,
            };
            if (!saved.name) { nameInput.focus(); throw new Error("Give the bar a name."); }
            saved.id = await App.store.saveBar({ ...saved, id: editing ? bar.id : undefined });
            close();
            ui.toast("Saved.");
            if (typeof onSaved === "function") {
              try { onSaved(saved); } catch (err) { reportError(err); }
            }
          });
        });

        // The map needs the sheet on screen to know its size.
        picker = App.map.create(mapEl, point ? { center: point, zoom: PICK_ZOOM } : {});
        picker.onMapClick((at) => setPoint(at));
        setPoint(point);
        requestAnimationFrame(() => {
          if (!picker) return;
          picker.invalidate();
          if (point) picker.setView(point);
        });
        if (!editing && !nameInput.value) nameInput.focus();
        // Opened with a name already typed (from Setup, or from the list's search): look it up now.
        if (!editing && !point && nameInput.value.trim() && navigator.onLine !== false) find({ quiet: true });
      },
    });
  }

  // --- list ------------------------------------------------------------------------------
  function barRow(bar, onOpen) {
    const end = [];
    if (bar.unsynced) end.push(h("span", { class: "pg-chip warn" }, U.icon("cloudOff"), "Not synced"));
    if (bar.games > 0) end.push(h("span", { class: "pg-bar-games" }, U.plural(bar.games, "game")));
    end.push(U.icon("right"));
    return h("li", {}, h("button", { type: "button", class: "pg-row", onclick: () => onOpen(bar) },
      h("span", { class: "pg-row-main" },
        h("strong", {}, bar.name),
        h("small", {}, located(bar)
          ? (bar.address || "On the map")
          : ["No location yet", bar.address].filter(Boolean).join(" · "))),
      h("span", { class: "pg-row-end" }, end)));
  }

  function listPane(host, state) {
    let filter = state.filter;
    const input = h("input", { type: "search", placeholder: "Search bars", "aria-label": "Search bars",
      autocomplete: "off", value: filter });
    const search = h("div", { class: "pg-search" }, U.icon("search"), input);
    const out = h("div", { class: "pg-stack" });
    host.append(search, out);
    input.addEventListener("input", () => { filter = input.value; state.filter = filter; update(); });

    function update() {
      Core.clear(out);
      const bars = state.bars;
      search.classList.toggle("pg-hidden", !bars || !bars.length);
      if (!bars) {
        if (!state.error) out.append(h("p", { class: "pg-loading" }, "Loading…"));
        return;
      }
      if (!bars.length) {
        out.append(h("div", { class: "pg-card" }, U.empty("beer", "No bars yet",
          "Add the bars your crew plays. They're shared by everyone, so each course can pick from them.",
          U.button("Add the first bar", { kind: "primary", icon: "plus", onclick: () => edit(null) }))));
        return;
      }
      const words = fold(filter).split(/\s+/).filter(Boolean);
      const shown = words.length
        ? bars.filter((bar) => { const text = fold(`${bar.name} ${bar.address}`); return words.every((w) => text.includes(w)); })
        : bars;
      if (!shown.length) {
        // This box only searches the crew's own list. Adding a bar is where the map is searched.
        const typed = filter.trim().replace(/\s+/g, " ");
        out.append(h("div", { class: "pg-card pg-bar-none" },
          h("p", {}, `“${typed}” isn't in your crew's bars yet.`),
          U.button(`Add “${typed.slice(0, 80)}”`, { kind: "primary", icon: "plus",
            onclick: () => edit(null, { name: typed.slice(0, 80) }) })));
        return;
      }
      out.append(h("section", { class: "pg-card pg-card-flush" },
        h("ul", { class: "pg-list" }, shown.map((bar) => barRow(bar, edit)))));
    }
    return { update, destroy() {} };
  }

  // --- map -------------------------------------------------------------------------------
  function mapPane(host, state) {
    const mapEl = h("div", { class: "pg-bars-map" });
    const locate = U.iconButton("locate", "Show where I am", { kind: "pg-map-locate" });
    const detail = h("div", { class: "pg-bar-detail-slot" });
    const unplaced = h("div", { class: "pg-stack" });
    host.append(h("div", { class: "pg-map-box" }, mapEl, locate), detail, unplaced);

    let map = App.map.create(mapEl);
    let selected = null;
    let lastCount = -1;

    locate.addEventListener("click", () => {
      if (!map) return;
      locate.disabled = true;
      map.locate()
        .then((here) => { if (map) map.setView(here, Math.max(map.map.getZoom(), 15)); })
        .catch(reportError)
        .finally(() => { locate.disabled = false; });
    });
    map.onPinClick((pin) => { selected = selected === pin.id ? null : pin.id; draw(false); });
    map.onMapClick(() => { if (selected) { selected = null; draw(false); } });

    function pins(bars) {
      return bars.filter(located).map((bar) => ({ id: bar.id, lat: bar.lat, lng: bar.lng, title: bar.name,
        kind: "bar", active: bar.id === selected }));
    }

    function draw(fitIfChanged) {
      if (!map) return;
      const bars = state.bars || [];
      const placed = pins(bars);
      if (selected && !placed.some((p) => p.id === selected)) selected = null;
      const fit = fitIfChanged && state.bars !== null && placed.length !== lastCount;
      if (fit) lastCount = placed.length;
      map.setPins(placed, { fit });

      Core.clear(detail);
      const bar = selected ? bars.find((b) => b.id === selected) : null;
      if (bar) {
        detail.append(h("section", { class: "pg-card pg-bar-detail" },
          h("div", { class: "pg-row-main" },
            h("strong", {}, bar.name),
            h("small", {}, bar.address || "No address yet"),
            bar.notes ? h("small", {}, bar.notes) : null),
          h("div", { class: "pg-actions" },
            U.button("Edit", { icon: "edit", small: true, onclick: () => edit(bar) }),
            h("a", { class: "pg-btn pg-btn-soft pg-btn-sm", href: App.map.directionsUrl(bar), target: "_blank",
              rel: "noopener" }, U.icon("map"), h("span", {}, "Directions")),
            bar.unsynced ? h("span", { class: "pg-chip warn" }, U.icon("cloudOff"), "Not synced") : null)));
      }
      detail.classList.toggle("pg-hidden", !bar);

      Core.clear(unplaced);
      unplaced.classList.toggle("pg-hidden", state.bars === null);
      if (state.bars === null) return;
      if (!bars.length) {
        unplaced.append(h("p", { class: "pg-hint" }, "No bars yet. Add one and give it a location to see it here."));
        return;
      }
      const missing = bars.filter((b) => !located(b));
      if (!placed.length) {
        unplaced.append(h("p", { class: "pg-hint" }, "None of your bars has a location yet. Open one to place it."));
      }
      if (missing.length) {
        unplaced.append(h("section", { class: "pg-card pg-card-flush" },
          h("h2", {}, "Not on the map yet"),
          h("ul", { class: "pg-list" }, missing.map((b) => barRow(b, edit)))));
      }
    }

    return {
      update() { draw(true); },
      destroy() { if (map) { map.destroy(); map = null; } },
    };
  }

  // --- the screen ------------------------------------------------------------------------
  Core.router.add("/bars", {
    title: "Bars",
    access: "user",
    nav: { label: "Bars", order: 10 },
    render(view) {
      const state = { bars: null, offline: false, error: null, filter: "" };
      const status = h("div", { class: "pg-stack pg-hidden" });
      const body = h("div", { class: "pg-stack" });
      let pane = null;

      const show = (value) => {
        if (pane) pane.destroy();
        mode = value;
        Core.clear(body);
        pane = (mode === "map" ? mapPane : listPane)(body, state);
        pane.update();
      };
      const switcher = U.segmented({ options: MODES, value: mode, label: "Show bars as",
        onChange: (value) => { if (value !== mode || !pane) show(value); } });

      view.append(h("div", { class: "pg-stack" },
        h("header", { class: "pg-head" }, h("h1", {}, "Bars"),
          U.button("Add bar", { kind: "primary", icon: "plus", onclick: () => edit(null) })),
        switcher, status, body));
      show(mode);

      const watcher = App.store.watchBars((result, err) => {
        try {
          Core.clear(status);
          if (err) {
            state.error = err;
            status.append(U.notice(ui.errorMessage(err), "warn"));
          } else {
            state.error = null;
            state.bars = result.bars;
            state.offline = result.offline;
            if (result.offline) status.append(U.notice("Offline: showing the last copy.", "warn"));
          }
          status.classList.toggle("pg-hidden", !status.firstChild);
          if (pane) pane.update();
        } catch (problem) {
          reportError(problem);
        }
      });

      return () => {
        watcher.stop();
        if (pane) { pane.destroy(); pane = null; }
      };
    },
  });

  App.bars = { edit };
})();
