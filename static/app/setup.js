// A game's Setup tab: the details, the course (bar, drink and par for each
// hole, hazards, order), the players, and the penalties and rewards on offer.
// Used for planning, and still there mid-round for a late arrival or a wrong par.
// Mounted by static/app/game.js: App.setup.tab(box, state, actions).
(() => {
  const { h, ui } = Core;
  const U = App.util;
  const S = App.store;

  const MAX_HOLES = 36;
  const MAX_PLAYERS = 60;
  const MAX_RULES = 40;
  const FAR_METERS = 800;

  const report = (err) => ui.toast(ui.errorMessage(err), "error");
  const send = (game, op, label) => S.op(game.id, op, label).catch(report);
  const located = (hole) => typeof hole.lat === "number" && typeof hole.lng === "number";
  const lower = (text) => String(text || "").trim().toLowerCase();
  const userName = (user) => user.display_name || user.username;

  // --- details ------------------------------------------------------------------------
  function detailsSheet(state) {
    const game = state.view.game;
    U.sheet({
      title: "Details",
      render(body, close) {
        const form = h("form", { class: "pg-form", novalidate: true },
          ui.field("Name", { name: "title", required: true, maxlength: 80, value: game.title, autocomplete: "off" }),
          ui.field("Date", { name: "play_date", type: "date", value: game.play_date || "" }),
          ui.field("Forfeit for last place", { name: "forfeit", maxlength: 200, value: game.forfeit || "", autocomplete: "off",
            placeholder: "Wears the outfit to work on Monday", hint: "Agree on it before the first hole." }),
          ui.field("Caddie", { name: "caddie", maxlength: 80, value: game.caddie || "", autocomplete: "off",
            hint: "Optional: whoever keeps the group moving and settles arguments." }),
          ui.field("Notes", { name: "notes", tag: "textarea", maxlength: 2000, rows: 3,
            placeholder: "Dress code, meeting point, time per hole" }),
          h("div", { class: "pg-actions pg-actions-end" }, U.button("Save", { kind: "primary", type: "submit", icon: "check" })));
        form.elements.notes.value = game.notes || "";
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const v = ui.values(form);
            const title = v.title.trim();
            if (!title) throw new Error("The game needs a name.");
            await S.op(game.id, { type: "game.update", title, play_date: v.play_date || "", forfeit: v.forfeit.trim(),
              caddie: v.caddie.trim(), notes: v.notes.trim() }, `Update “${title}”`);
            close();
          });
        });
        body.append(form);
      },
    });
  }

  // --- a hole -------------------------------------------------------------------------
  function holeSheet(state, holeId) {
    const game = state.view.game;
    const existing = holeId ? game.holes.find((x) => x.id === holeId) : null;
    const number = existing ? game.holes.indexOf(existing) + 1 : game.holes.length + 1;
    const draft = existing
      ? { id: existing.id, bar_id: existing.bar_id, bar_name: existing.bar_name, drink: existing.drink, par: existing.par,
        water: existing.water, bunker: existing.bunker, note: existing.note }
      : { id: Core.uuid(), bar_id: null, bar_name: "", drink: "", par: 3, water: false, bunker: false, note: "" };
    let bars = [];

    U.sheet({
      title: existing ? `Hole ${number}` : `Add hole ${number}`,
      render(body, close) {
        const name = h("input", { type: "text", maxlength: 80, autocomplete: "off", placeholder: "Search your bars, or type a name",
          "aria-label": "Bar", value: draft.bar_name });
        const picks = h("ul", { class: "pg-pick" });
        const drink = h("input", { type: "text", maxlength: 80, autocomplete: "off", placeholder: "Pint of lager, or leave it open",
          "aria-label": "Drink", value: draft.drink });
        const par = U.stepper({ value: draft.par, min: 1, max: 20, label: "par", onChange: (value) => { draft.par = value; } });
        const water = h("input", { type: "checkbox", checked: draft.water });
        const bunker = h("input", { type: "checkbox", checked: draft.bunker });
        const note = h("input", { type: "text", maxlength: 200, autocomplete: "off", placeholder: "Back room, cash only…",
          "aria-label": "Note", value: draft.note });

        const choose = (bar) => {
          draft.bar_id = bar.id;
          draft.bar_name = bar.name;
          name.value = bar.name;
          drawPicks();
        };
        function drawPicks() {
          const typed = lower(name.value);
          const matches = bars.filter((bar) => !typed || lower(bar.name).includes(typed) || lower(bar.address).includes(typed));
          const exact = bars.some((bar) => lower(bar.name) === typed);
          const rows = matches.slice(0, 6).map((bar) => h("li", {}, h("button", { type: "button",
            class: draft.bar_id === bar.id ? "on" : null, onclick: () => choose(bar) },
          U.icon(draft.bar_id === bar.id ? "check" : "pin"),
          h("span", {}, bar.name, h("small", {}, bar.address || (bar.lat === null ? "Not on the map yet" : "On the map"))))));
          if (typed && !exact && App.bars) {
            rows.push(h("li", {}, h("button", { type: "button",
              onclick: () => App.bars.edit(null, { name: name.value.trim(), onSaved: (bar) => { bars = bars.concat([bar]); choose(bar); } }) },
            U.icon("plus"), h("span", {}, `Add “${name.value.trim()}” to Bars`, h("small", {}, "To put it on the map and reuse it")))));
          }
          Core.clear(picks).append(...rows);
          picks.classList.toggle("pg-hidden", !rows.length);
        }
        name.addEventListener("input", () => {
          draft.bar_name = name.value;
          const linked = bars.find((bar) => bar.id === draft.bar_id);
          if (!linked || lower(linked.name) !== lower(name.value)) draft.bar_id = null;
          drawPicks();
        });
        S.bars().then((result) => { bars = result.bars; drawPicks(); }, () => { drawPicks(); });

        const drinks = h("details", { class: "pg-more" }, h("summary", {}, U.icon("list"), "Pick from the drinks list"),
          h("div", { class: "pg-drink-groups" }, S.DRINKS.map((group) => h("div", {}, h("h4", {}, group.group),
            h("div", { class: "pg-chips" }, group.drinks.map((item) => h("button", { type: "button", class: "pg-chip",
              onclick: () => { drink.value = item.label; draft.par = item.par; par.setValue(item.par); drinks.open = false; } },
            item.label, h("b", {}, String(item.par)))))))));

        const form = h("form", { class: "pg-form", novalidate: true },
          h("div", { class: "core-field" }, h("label", {}, "Bar"), name, picks),
          h("div", { class: "core-field" }, h("label", {}, "Drink"), drink, drinks),
          h("div", { class: "pg-par-row" }, h("span", {}, "Par", h("small", {}, "Sips it should take")), par),
          h("label", { class: "pg-toggle" }, water,
            h("span", {}, "Water hazard", h("small", {}, "No bathroom breaks at this bar. Breaking it costs +2."))),
          h("label", { class: "pg-toggle" }, bunker,
            h("span", {}, "Bunker", h("small", {}, "A shot, downed in one, to get out. Failing costs +2."))),
          h("div", { class: "core-field" }, h("label", {}, "Note"), note),
          h("div", { class: "pg-actions" },
            existing ? U.button("Remove hole", { kind: "danger", icon: "trash", onclick: async () => {
              const scored = state.view.game.scores.some((s) => s.hole_id === existing.id && s.strokes !== null);
              if (!(await ui.confirm(scored ? `Remove hole ${number}? Its scores go with it.` : `Remove hole ${number}?`,
                { confirmLabel: "Remove", danger: true }))) return;
              await send(game, { type: "hole.delete", id: existing.id }, `Remove hole ${number}`);
              close();
            } }) : null,
            h("span", { class: "pg-grow" }),
            U.button(existing ? "Save" : "Add hole", { kind: "primary", type: "submit", icon: "check" })));
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const hole = { id: draft.id, bar_id: draft.bar_id, bar_name: name.value.trim(), drink: drink.value.trim(),
              par: draft.par, water: water.checked, bunker: bunker.checked, note: note.value.trim() };
            await S.op(game.id, { type: "hole.put", hole }, `Hole ${number}: ${hole.bar_name || "no bar yet"}`);
            close();
          });
        });
        body.append(form);
        drawPicks();
      },
    });
  }

  // --- a player -----------------------------------------------------------------------
  function playerSheet(state, playerId, people) {
    const game = state.view.game;
    const player = game.players.find((p) => p.id === playerId);
    if (!player) return;
    U.sheet({
      title: player.name,
      render(body, close) {
        const taken = new Set(game.players.filter((p) => p.id !== playerId && p.user_id).map((p) => p.user_id));
        const account = h("select", { name: "user_id", "aria-label": "Account" }, h("option", { value: "" }, "No account"),
          people.users.filter((user) => !taken.has(user.id)).map((user) =>
            h("option", { value: String(user.id), selected: user.id === player.user_id }, `${userName(user)} (@${user.username})`)));
        // A link to an account we can't see right now (offline) is kept as it is.
        if (player.user_id && !people.users.some((user) => user.id === player.user_id)) {
          account.append(h("option", { value: String(player.user_id), selected: true }, player.display_name || player.username || "Linked account"));
        }
        const form = h("form", { class: "pg-form", novalidate: true },
          ui.field("Name", { name: "name", required: true, maxlength: 40, value: player.name, autocomplete: "off" }),
          h("div", { class: "core-field" }, h("label", {}, "Account"), account,
            h("small", {}, "Optional. Linking shows this round on their own history later.")),
          h("div", { class: "pg-actions" },
            U.button("Remove", { kind: "danger", icon: "trash", onclick: async () => {
              const scored = state.view.game.scores.some((s) => s.player_id === playerId);
              if (!(await ui.confirm(scored ? `Remove ${player.name}? Their scores go too.` : `Remove ${player.name}?`,
                { confirmLabel: "Remove", danger: true }))) return;
              await send(game, { type: "player.delete", id: playerId }, `Remove ${player.name}`);
              close();
            } }),
            h("span", { class: "pg-grow" }),
            U.button("Save", { kind: "primary", type: "submit", icon: "check" })));
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const name = form.elements.name.value.trim();
            if (!name) throw new Error("A player needs a name.");
            await S.op(game.id, { type: "player.put", player: { id: playerId, name, user_id: account.value ? Number(account.value) : null } },
              `Update player ${name}`);
            close();
          });
        });
        body.append(form);
      },
    });
  }

  // --- a penalty or reward ---------------------------------------------------------------
  function ruleSheet(state, ruleId) {
    const game = state.view.game;
    const existing = ruleId ? game.rules.find((r) => r.id === ruleId) : null;
    let strokes = existing ? existing.strokes : 2;
    U.sheet({
      title: existing ? "Change it" : "Add a penalty or reward",
      render(body, close) {
        const amount = U.stepper({ value: strokes, min: -50, max: 50, label: "strokes", format: U.signed,
          onChange: (value) => { strokes = value; } });
        const form = h("form", { class: "pg-form", novalidate: true },
          ui.field("What for", { name: "label", required: true, maxlength: 80, autocomplete: "off",
            value: existing ? existing.label : "", placeholder: "Spill a drink" }),
          h("div", { class: "pg-par-row" }, h("span", {}, "Strokes", h("small", {}, "Below zero is a reward.")), amount),
          h("div", { class: "pg-actions" },
            existing ? U.button("Remove", { kind: "danger", icon: "trash", onclick: async () => {
              await send(game, { type: "rule.delete", id: existing.id }, `Remove “${existing.label}”`);
              close();
            } }) : null,
            h("span", { class: "pg-grow" }),
            U.button(existing ? "Save" : "Add", { kind: "primary", type: "submit", icon: "check" })));
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const label = form.elements.label.value.trim();
            if (!label) throw new Error("Say what it's for.");
            if (!strokes) throw new Error("Zero strokes wouldn't change anything.");
            await S.op(game.id, { type: "rule.put", rule: { id: existing ? existing.id : Core.uuid(), label, strokes } },
              `${U.signed(strokes)} ${label}`);
            close();
          });
        });
        body.append(form);
        if (!existing) form.elements.label.focus();
      },
    });
  }

  // --- the tab --------------------------------------------------------------------------
  function tab(box, state, actions) {
    let people = { users: [], names: [] };
    const statusBox = h("div", {});
    const detailsBody = h("div", {});
    const courseCount = h("span", { class: "pg-count" });
    const courseList = h("ol", { class: "pg-list" });
    const courseTips = h("div", { class: "pg-stack pg-pad-x" });
    const playerCount = h("span", { class: "pg-count" });
    const playerList = h("ul", { class: "pg-list" });
    const playerInput = h("input", { type: "text", maxlength: 40, autocomplete: "off", enterkeyhint: "done",
      placeholder: "Add a player", "aria-label": "Add a player" });
    const suggestions = h("div", { class: "pg-suggest" });
    const ruleCount = h("span", { class: "pg-count" });
    const ruleList = h("ul", { class: "pg-list" });
    const guide = h("div", { class: "pg-chips" });
    const guideBox = h("details", { class: "pg-more pg-pad-x" }, h("summary", {}, U.icon("list"), "Add from the pub golf guide"), guide);

    const game = () => state.view.game;

    function addPlayer(name, userId) {
      const g = game();
      name = name.trim();
      if (!name) { playerInput.focus(); return; }
      if (g.players.length >= MAX_PLAYERS) { ui.toast(`A game holds ${MAX_PLAYERS} players at most.`, "error"); return; }
      if (g.players.some((p) => lower(p.name) === lower(name))) { ui.toast(`${name} is already playing.`, "error"); return; }
      if (userId === undefined) {
        // Typed a name that is exactly one account's name: link them.
        const linked = new Set(g.players.map((p) => p.user_id).filter(Boolean));
        const matches = people.users.filter((user) => !linked.has(user.id)
          && (lower(user.display_name) === lower(name) || lower(user.username) === lower(name)));
        userId = matches.length === 1 ? matches[0].id : null;
      }
      send(g, { type: "player.put", player: { id: Core.uuid(), name, user_id: userId } }, `Add player ${name}`);
      playerInput.value = "";
      drawSuggestions();
    }

    function drawSuggestions() {
      const g = game();
      if (!g) return;
      const typed = lower(playerInput.value);
      const linked = new Set(g.players.map((p) => p.user_id).filter(Boolean));
      const names = new Set(g.players.map((p) => lower(p.name)));
      const options = [];
      for (const user of people.users) {
        if (!linked.has(user.id) && !names.has(lower(userName(user)))) options.push({ name: userName(user), userId: user.id, sub: `@${user.username}` });
      }
      for (const past of people.names) {
        if (!past.user_id && !names.has(lower(past.name)) && !options.some((o) => lower(o.name) === lower(past.name))) {
          options.push({ name: past.name, userId: null, sub: "" });
        }
      }
      const shown = options.filter((o) => !typed || lower(o.name).includes(typed) || lower(o.sub).includes(typed)).slice(0, 10);
      Core.clear(suggestions).append(...shown.map((o) => h("button", { type: "button", class: "pg-chip" + (o.userId ? " accent" : ""),
        title: o.userId ? `Has an account (${o.sub})` : "Played before", onclick: () => addPlayer(o.name, o.userId) },
      U.icon(o.userId ? "link" : "plus"), o.name)));
      suggestions.classList.toggle("pg-hidden", !shown.length);
    }
    playerInput.addEventListener("input", drawSuggestions);
    playerInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addPlayer(playerInput.value); } });

    function move(holeId, delta) {
      const g = game();
      const ids = g.holes.map((x) => x.id);
      const from = ids.indexOf(holeId);
      const to = from + delta;
      if (from === -1 || to < 0 || to >= ids.length) return;
      ids.splice(to, 0, ids.splice(from, 1)[0]);
      send(g, { type: "holes.order", ids }, "Reorder the holes");
    }

    function drawStatus(g) {
      Core.clear(statusBox);
      const ready = g.holes.length > 0 && g.players.length > 0;
      if (g.status === "planned") {
        statusBox.append(h("div", { class: "pg-big-action" },
          h("h2", {}, ready ? "Ready to tee off?" : "Plan the round"),
          h("p", {}, ready ? `${U.plural(g.holes.length, "hole")}, ${U.plural(g.players.length, "player")}. Start when you're at the first bar.`
            : "Add the holes and the players below. You can keep changing things after the round starts."),
          U.button("Start the round", { kind: "primary", block: true, icon: "play", disabled: !ready,
            onclick: () => actions.setStatus("live") })));
      } else if (g.status === "live") {
        statusBox.append(h("div", { class: "pg-actions" },
          h("span", { class: "pg-grow pg-muted" }, "The round is on. Changes here apply straight away."),
          U.button("Finish", { kind: "soft", small: true, icon: "trophy", onclick: () => actions.setStatus("finished") })));
      } else {
        statusBox.append(h("div", { class: "pg-actions" },
          h("span", { class: "pg-grow pg-muted" }, "This round is finished."),
          U.button("Reopen", { kind: "soft", small: true, icon: "undo", onclick: () => actions.setStatus("live") })));
      }
    }

    function drawDetails(g) {
      const facts = [
        ["Date", g.play_date ? U.formatDay(g.play_date) : ""],
        ["Forfeit", g.forfeit],
        ["Caddie", g.caddie],
        ["Notes", g.notes],
      ].filter(([, value]) => value);
      Core.clear(detailsBody).append(facts.length
        ? h("dl", { class: "pg-facts" }, facts.map(([label, value]) => [h("dt", {}, label), h("dd", {}, value)]))
        : h("p", { class: "pg-hint" }, "No date, forfeit or notes yet."));
    }

    function drawCourse(g) {
      const par = g.holes.reduce((n, x) => n + x.par, 0);
      courseCount.textContent = g.holes.length ? `${U.plural(g.holes.length, "hole")} · par ${par}` : "";
      const refocus = U.holdFocus(courseList);
      Core.clear(courseList).append(...g.holes.map((hole, i) => h("li", { class: "pg-course-row" },
        h("button", { type: "button", class: "pg-row", onclick: () => holeSheet(state, hole.id) },
          h("span", { class: "pg-num-pill" }, String(i + 1)),
          h("span", { class: "pg-row-main" },
            h("strong", {}, hole.bar_name || "No bar yet"),
            h("small", {}, [hole.drink || "Any drink", `par ${hole.par}`, hole.water ? "water hazard" : null,
              hole.bunker ? "bunker" : null, hole.bar_name && !located(hole) ? "not on the map" : null].filter(Boolean).join(" · ")))),
        U.iconButton("up", `Move hole ${i + 1} up`, { disabled: i === 0, "data-focus": `up:${hole.id}`,
          onclick: () => move(hole.id, -1) }),
        U.iconButton("down", `Move hole ${i + 1} down`, { disabled: i === g.holes.length - 1,
          "data-focus": `down:${hole.id}`, onclick: () => move(hole.id, 1) }))));
      refocus();
      // Planning help: how far the walks are.
      Core.clear(courseTips);
      let total = 0;
      let previous = null;
      let longest = null;
      g.holes.forEach((hole, i) => {
        if (!located(hole)) return;
        if (previous) {
          const meters = App.map.distanceMeters(previous.hole, hole);
          total += meters;
          if (meters > FAR_METERS && (!longest || meters > longest.meters)) longest = { meters, from: previous.number, to: i + 1 };
        }
        previous = { hole, number: i + 1 };
      });
      if (longest) {
        courseTips.append(U.notice(`Hole ${longest.from} to hole ${longest.to} is a long walk: ${U.distance(longest.meters)}, `
          + `about ${U.walkMinutes(longest.meters)} minutes.`, "warn", "walk"));
      }
      if (total) {
        courseTips.append(h("p", { class: "pg-hint" }, `About ${U.distance(total)} of walking in all. See it on the Map tab.`));
      }
    }

    function drawPlayers(g) {
      playerCount.textContent = g.players.length ? String(g.players.length) : "";
      Core.clear(playerList).append(...g.players.map((player) => h("li", {},
        h("button", { type: "button", class: "pg-row", onclick: () => playerSheet(state, player.id, people) },
          U.avatar(player.name),
          h("span", { class: "pg-row-main" }, h("strong", {}, player.name),
            h("small", {}, player.user_id ? `Linked to ${player.username ? "@" + player.username : "an account"}` : "No account")),
          h("span", { class: "pg-row-end" }, player.user_id ? U.icon("link") : null, U.icon("right"))))));
      drawSuggestions();
    }

    function drawRules(g) {
      ruleCount.textContent = g.rules.length ? String(g.rules.length) : "";
      Core.clear(ruleList).append(...g.rules.map((rule) => h("li", {},
        h("button", { type: "button", class: "pg-row", onclick: () => ruleSheet(state, rule.id) },
          h("span", { class: "pg-row-main" }, h("strong", {}, rule.label)),
          h("span", { class: "pg-row-end" },
            h("span", { class: "pg-chip " + (rule.strokes < 0 ? "good" : "bad") }, U.signed(rule.strokes)), U.icon("right"))))));
      const have = new Set(g.rules.map((r) => lower(r.label)));
      const offers = S.HOUSE_RULES.concat(S.GUIDE_RULES).filter((rule) => !have.has(lower(rule.label)));
      Core.clear(guide).append(...offers.map((rule) => h("button", { type: "button", class: "pg-chip pg-rule-chip",
        onclick: () => {
          if (game().rules.length >= MAX_RULES) { ui.toast(`A game holds ${MAX_RULES} of these at most.`, "error"); return; }
          send(game(), { type: "rule.put", rule: { id: Core.uuid(), label: rule.label, strokes: rule.strokes } },
            `${U.signed(rule.strokes)} ${rule.label}`);
        } }, rule.label, h("b", {}, U.signed(rule.strokes)))));
      guideBox.classList.toggle("pg-hidden", !offers.length);
    }

    box.append(
      statusBox,
      h("section", { class: "pg-card" },
        h("h2", {}, "Details", h("span", { class: "pg-count" },
          U.button("Edit", { kind: "ghost", small: true, icon: "edit", onclick: () => detailsSheet(state) }))),
        detailsBody),
      h("section", { class: "pg-card pg-card-flush" }, h("h2", {}, "Course", courseCount), courseList, courseTips,
        h("div", { class: "pg-add-row" }, U.button("Add a hole", { kind: "soft", icon: "plus", block: true, onclick: () => {
          if (game().holes.length >= MAX_HOLES) { ui.toast(`A course holds ${MAX_HOLES} holes at most.`, "error"); return; }
          holeSheet(state, null);
        } }))),
      h("section", { class: "pg-card pg-card-flush" }, h("h2", {}, "Players", playerCount), playerList,
        h("div", { class: "pg-add-row" }, playerInput,
          U.button("Add", { kind: "soft", icon: "plus", onclick: () => addPlayer(playerInput.value) })),
        suggestions),
      h("section", { class: "pg-card pg-card-flush" }, h("h2", {}, "Penalties and rewards", ruleCount),
        h("p", { class: "pg-hint pg-pad-x" }, "One tap away while scoring, behind each player's name."),
        ruleList, guideBox,
        h("div", { class: "pg-add-row" }, U.button("Add your own", { kind: "soft", icon: "plus", block: true, onclick: () => {
          if (game().rules.length >= MAX_RULES) { ui.toast(`A game holds ${MAX_RULES} of these at most.`, "error"); return; }
          ruleSheet(state, null);
        } }))),
      h("div", { class: "pg-actions pg-actions-center" },
        U.button("Delete this game", { kind: "ghost", small: true, icon: "trash", onclick: () => actions.remove() })));

    // Who could be playing: accounts, and names from earlier games.
    S.people().then((result) => { people = result; if (game()) { drawPlayers(game()); } }, () => {});

    return {
      update(g) {
        drawStatus(g);
        drawDetails(g);
        drawCourse(g);
        drawPlayers(g);
        drawRules(g);
      },
      destroy() {},
    };
  }

  App.setup = { tab };
})();
